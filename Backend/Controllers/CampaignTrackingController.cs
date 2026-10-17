using System.Data;
using System.Net;
using Backend.Data;
using Backend.Services;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;

namespace Backend.Controllers;

[ApiController]
[Route("api/campaign-tracking")]
public sealed class CampaignTrackingController(SqlConnectionFactory factory) : ControllerBase
{
    private static readonly byte[] Pixel=Convert.FromBase64String("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==");

    [HttpGet("open/{token:guid}")]
    public async Task<IActionResult> Open(Guid token,CancellationToken cancellationToken)
    {
        await RecordAsync(token,"open",string.Empty,cancellationToken);
        return File(Pixel,"image/gif");
    }

    [HttpGet("click/{token:guid}")]
    public async Task<IActionResult> Click(Guid token,[FromQuery] string? url,CancellationToken cancellationToken)
    {
        if(string.IsNullOrWhiteSpace(url)||url.Length>512
            || !Uri.TryCreate(url,UriKind.Absolute,out var target)
            || target.Scheme is not ("http" or "https"))return BadRequest(new{message="The tracked link is invalid."});
        await RecordAsync(token,"click",target.ToString(),cancellationToken);
        return Redirect(target.ToString());
    }

    private async Task RecordAsync(Guid token,string eventType,string targetUrl,CancellationToken cancellationToken)
    {
        var ip=HttpContext.Connection.RemoteIpAddress;
        var userAgent=Request.Headers.UserAgent.ToString();
        userAgent=userAgent[..Math.Min(500,userAgent.Length)];
        CampaignOpenDecision? openDecision=null;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(cancellationToken);
        if(eventType=="open")
        {
            var requestedAt=DateTimeOffset.UtcNow;
            const string contextSql="""
                SELECT message.sent_at,
                       (SELECT COUNT(DISTINCT recent.message_id)
                        FROM lead_management.campaign_tracking_requests recent
                        WHERE recent.ip_address=@ip AND recent.message_id<>message.id
                          AND recent.occurred_at>=DATEADD(minute,-1,SYSUTCDATETIME())),
                       (SELECT MAX(recent.occurred_at)
                        FROM lead_management.campaign_tracking_requests recent
                        WHERE recent.message_id=message.id AND recent.classification='machine')
                FROM lead_management.campaign_messages message
                WHERE message.tracking_token=@token AND message.status='sent';
                """;
            await using var contextCommand=new SqlCommand(contextSql,connection);
            contextCommand.Parameters.Add("@token",SqlDbType.UniqueIdentifier).Value=token;
            contextCommand.Parameters.Add("@ip",SqlDbType.VarChar,64).Value=(object?)ip?.ToString()??DBNull.Value;
            await using var reader=await contextCommand.ExecuteReaderAsync(cancellationToken);
            if(!await reader.ReadAsync(cancellationToken)||reader.IsDBNull(0))return;
            var sentAt=reader.GetFieldValue<DateTimeOffset>(0);
            var recentMessages=reader.GetInt32(1);
            DateTimeOffset? previousMachineOpenAt=reader.IsDBNull(2)?null:reader.GetFieldValue<DateTimeOffset>(2);
            openDecision=CampaignOpenClassifier.AcceptRepeatMachineOpen(
                CampaignOpenClassifier.Classify(sentAt,requestedAt,ip,userAgent,recentMessages),
                previousMachineOpenAt,requestedAt);
        }
        const string sql="""
            SET XACT_ABORT ON;
            BEGIN TRANSACTION;
            EXEC sys.sp_set_session_context @key=N'app.actor', @value=N'Campaign tracking';
            IF @eventType='open'
                INSERT lead_management.campaign_tracking_requests(
                    company_id,campaign_id,message_id,ip_address,user_agent,classification,classification_reason)
                SELECT message.company_id,message.campaign_id,message.id,@ip,@userAgent,@classification,@classificationReason
                FROM lead_management.campaign_messages message
                WHERE message.tracking_token=@token AND message.status='sent';
            DECLARE @opened table(
                company_id uniqueidentifier NOT NULL,
                prospect_id bigint NOT NULL,
                owner_user_id uniqueidentifier NOT NULL,
                prospect_name nvarchar(200) NOT NULL,
                campaign_id bigint NOT NULL);
            IF @eventType='open' AND @acceptOpen=1
                UPDATE prospect
                SET status='Email Opened',opened_at=COALESCE(prospect.opened_at,SYSUTCDATETIME()),updated_at=SYSUTCDATETIME()
                OUTPUT inserted.company_id,inserted.id,inserted.owner_user_id,inserted.name,message.campaign_id
                    INTO @opened(company_id,prospect_id,owner_user_id,prospect_name,campaign_id)
                FROM lead_management.prospects prospect
                JOIN lead_management.campaign_enrollments enrollment
                  ON enrollment.company_id=prospect.company_id AND enrollment.prospect_id=prospect.id
                JOIN lead_management.campaign_messages message
                  ON message.company_id=enrollment.company_id AND message.enrollment_id=enrollment.id
                WHERE message.tracking_token=@token AND message.status='sent' AND prospect.status IN ('Queued','Email Sent');
            INSERT lead_management.campaign_tracking_events(company_id,campaign_id,message_id,event_type,target_url,ip_address,user_agent)
            SELECT message.company_id,message.campaign_id,message.id,@eventType,@targetUrl,@ip,@userAgent
            FROM lead_management.campaign_messages message
            WHERE message.tracking_token=@token AND message.status='sent' AND (@eventType<>'open' OR @acceptOpen=1)
              AND NOT EXISTS(
                SELECT 1 FROM lead_management.campaign_tracking_events existing
                WHERE existing.message_id=message.id AND existing.event_type=@eventType AND existing.target_url=@targetUrl);

            INSERT lead_management.notifications(
                company_id,dedupe_key,kind,title,message,prospect_id,campaign_id)
            SELECT opened.company_id,
                   'campaign-email-opened:'+CONVERT(varchar(20),opened.prospect_id),
                   'campaign_email_opened',N'Email opened',opened.prospect_name+N' opened your email',
                   opened.prospect_id,opened.campaign_id
            FROM @opened opened
            WHERE NOT EXISTS(
                SELECT 1 FROM lead_management.notifications existing WITH(UPDLOCK,HOLDLOCK)
                WHERE existing.company_id=opened.company_id
                  AND existing.dedupe_key='campaign-email-opened:'+CONVERT(varchar(20),opened.prospect_id));

            ;WITH opened_notifications AS
            (
                SELECT opened.company_id,opened.owner_user_id,notification.id notification_id
                FROM @opened opened
                JOIN lead_management.notifications notification
                  ON notification.company_id=opened.company_id
                 AND notification.dedupe_key='campaign-email-opened:'+CONVERT(varchar(20),opened.prospect_id)
            ), recipients AS
            (
                SELECT target.company_id,target.notification_id,membership.user_id
                FROM opened_notifications target
                JOIN auth.company_memberships membership ON membership.company_id=target.company_id
                JOIN auth.users app_user ON app_user.id=membership.user_id AND app_user.is_active=1
                WHERE membership.status='active'
                  AND (membership.user_id=target.owner_user_id OR membership.role IN('company_admin','manager'))
                  AND EXISTS(SELECT 1 FROM auth.role_permissions permission
                      WHERE permission.role=membership.role AND permission.permission_code='prospects.read')
                UNION
                SELECT target.company_id,target.notification_id,app_user.id
                FROM opened_notifications target
                JOIN auth.users app_user ON app_user.is_active=1
                JOIN auth.user_roles user_role ON user_role.user_id=app_user.id
                JOIN auth.roles role ON role.id=user_role.role_id AND role.code='super_admin'
            )
            INSERT lead_management.notification_recipients(company_id,notification_id,user_id)
            SELECT recipient.company_id,recipient.notification_id,recipient.user_id
            FROM recipients recipient
            WHERE NOT EXISTS(SELECT 1 FROM lead_management.notification_recipients existing
                WHERE existing.notification_id=recipient.notification_id AND existing.user_id=recipient.user_id);
            COMMIT TRANSACTION;
            """;
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.Add("@token",SqlDbType.UniqueIdentifier).Value=token;
        command.Parameters.Add("@eventType",SqlDbType.VarChar,10).Value=eventType;
        command.Parameters.Add("@targetUrl",SqlDbType.NVarChar,512).Value=targetUrl;
        command.Parameters.Add("@ip",SqlDbType.VarChar,64).Value=(object?)ip?.ToString()??DBNull.Value;
        command.Parameters.Add("@userAgent",SqlDbType.NVarChar,500).Value=userAgent;
        command.Parameters.Add("@acceptOpen",SqlDbType.Bit).Value=openDecision?.IsAccepted??false;
        command.Parameters.Add("@classification",SqlDbType.VarChar,20).Value=openDecision?.DatabaseValue??"accepted";
        command.Parameters.Add("@classificationReason",SqlDbType.VarChar,50).Value=openDecision?.Reason??"click";
        try
        {
            await command.ExecuteNonQueryAsync(cancellationToken);
        }
        catch (SqlException exception) when (exception.Number is 2601 or 2627)
        {
            // The unique event key makes tracking idempotent when clients retry
            // a pixel or redirect concurrently.
        }
    }
}
