using System.Data;
using System.Text.Json;
using Backend.Contracts;
using Backend.Security;
using Backend.Services;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class CampaignsRepository(
    SqlConnectionFactory factory,
    ITenantContextAccessor tenantAccessor)
{
    public async Task<IReadOnlyList<CampaignSummaryResponse>> ListAsync(string? status,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();
        const string sql="""
            WITH step_counts AS (
                SELECT campaign_id,COUNT(*) email_count
                FROM lead_management.campaign_steps
                WHERE company_id=@companyId GROUP BY campaign_id
            ), enrollment_counts AS (
                SELECT campaign_id,COUNT_BIG(*) audience_size,
                       SUM(CASE WHEN status='replied' THEN CAST(1 AS bigint) ELSE 0 END) reply_count,
                       SUM(CASE WHEN status='bounced' THEN CAST(1 AS bigint) ELSE 0 END) bounce_count,
                       SUM(CASE WHEN status='unsubscribed' THEN CAST(1 AS bigint) ELSE 0 END) unsubscribe_count,
                       SUM(CASE WHEN status='completed' THEN CAST(1 AS bigint) ELSE 0 END) completed_count,
                       MIN(CASE WHEN status='active' THEN next_send_at END) next_send_at
                FROM lead_management.campaign_enrollments
                WHERE company_id=@companyId GROUP BY campaign_id
            ), message_counts AS (
                SELECT campaign_id,SUM(CASE WHEN status='sent' THEN CAST(1 AS bigint) ELSE 0 END) sent_count,
                       SUM(CASE WHEN status='sent' AND sent_at>=CONVERT(date,SYSUTCDATETIME()) THEN CAST(1 AS bigint) ELSE 0 END) sent_today
                FROM lead_management.campaign_messages
                WHERE company_id=@companyId GROUP BY campaign_id
            ), tracking_counts AS (
                SELECT message.campaign_id,
                       COUNT_BIG(DISTINCT CASE WHEN tracking.event_type='open' THEN message.enrollment_id END) open_count,
                       SUM(CASE WHEN tracking.event_type='click' THEN CAST(1 AS bigint) ELSE 0 END) click_count
                FROM lead_management.campaign_tracking_events tracking
                JOIN lead_management.campaign_messages message
                  ON message.company_id=tracking.company_id AND message.id=tracking.message_id
                WHERE tracking.company_id=@companyId GROUP BY message.campaign_id
            )
            SELECT campaign.id,campaign.name,campaign.status,campaign.mailbox_id,mailbox.email_address,
                   campaign.audience_type,campaign.track_opens,campaign.track_links,
                   COALESCE(steps.email_count,0),COALESCE(enrollments.audience_size,0),COALESCE(messages.sent_count,0),
                   CAST(NULL AS bigint),
                   CASE WHEN campaign.track_opens=1 THEN COALESCE(tracking.open_count,0) END,
                   COALESCE(enrollments.reply_count,0),
                   CASE WHEN campaign.track_links=1 THEN COALESCE(tracking.click_count,0) END,
                   COALESCE(enrollments.bounce_count,0),COALESCE(enrollments.unsubscribe_count,0),COALESCE(enrollments.completed_count,0),
                    campaign.launched_at,campaign.created_at,campaign.updated_at,enrollments.next_send_at,
                    campaign.sending_timezone,campaign.sending_days,campaign.sending_start_time,campaign.sending_end_time,
                    campaign.daily_send_limit,COALESCE(messages.sent_today,0)
            FROM lead_management.campaigns campaign
            JOIN app_config.mailpool_mailboxes mailbox ON mailbox.company_id=campaign.company_id AND mailbox.id=campaign.mailbox_id
            LEFT JOIN step_counts steps ON steps.campaign_id=campaign.id
            LEFT JOIN enrollment_counts enrollments ON enrollments.campaign_id=campaign.id
            LEFT JOIN message_counts messages ON messages.campaign_id=campaign.id
            LEFT JOIN tracking_counts tracking ON tracking.campaign_id=campaign.id
            WHERE campaign.company_id=@companyId
              AND (@status IS NULL OR campaign.status=@status)
            ORDER BY campaign.updated_at DESC,campaign.id DESC;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",tenant.CompanyId);command.Parameters.AddWithValue("@status",(object?)status??DBNull.Value);
        await using var reader=await command.ExecuteReaderAsync(token);var rows=new List<CampaignSummaryResponse>();
        while(await reader.ReadAsync(token))
        {
            DateTimeOffset? nextSendAt=reader.IsDBNull(21)?null:reader.GetFieldValue<DateTimeOffset>(21);
            if(nextSendAt is not null&&reader.GetString(2)=="running")
            {
                var now=DateTimeOffset.UtcNow;
                var timezone=reader.GetString(22);var days=reader.GetByte(23);
                var start=TimeOnly.FromTimeSpan(reader.GetTimeSpan(24));var end=TimeOnly.FromTimeSpan(reader.GetTimeSpan(25));
                nextSendAt=reader.GetInt64(27)>=reader.GetInt32(26)
                    ? CampaignSchedule.NextOpeningAfter(now,timezone,days,start,end)
                    : CampaignSchedule.NextAllowed(nextSendAt.Value<now?now:nextSendAt.Value,timezone,days,start,end);
            }
            rows.Add(new(reader.GetInt64(0),reader.GetString(1),reader.GetString(2),reader.GetGuid(3),reader.GetString(4),reader.GetString(5),reader.GetBoolean(6),reader.GetBoolean(7),reader.GetInt32(8),reader.GetInt64(9),reader.GetInt64(10),reader.IsDBNull(11)?null:reader.GetInt64(11),reader.IsDBNull(12)?null:reader.GetInt64(12),reader.GetInt64(13),reader.IsDBNull(14)?null:reader.GetInt64(14),reader.GetInt64(15),reader.GetInt64(16),reader.GetInt64(17),reader.IsDBNull(18)?null:reader.GetFieldValue<DateTimeOffset>(18),reader.GetFieldValue<DateTimeOffset>(19),reader.GetFieldValue<DateTimeOffset>(20),nextSendAt));
        }
        return rows;
    }

    public async Task<CampaignResultsResponse?> GetResultsAsync(long id,CancellationToken token)
    {
        var campaign=(await ListAsync(null,token)).FirstOrDefault(item=>item.Id==id);
        return campaign is null?null:new(campaign.Id,campaign.Name,campaign.Status,campaign.MailboxEmail,campaign.EmailCount,campaign.AudienceSize,campaign.SentCount,campaign.DeliveredCount,campaign.OpenCount,campaign.ReplyCount,campaign.ClickCount,campaign.BounceCount,campaign.UnsubscribeCount,campaign.CompletedCount,campaign.LaunchedAt);
    }

    public async Task<bool> ChangeStatusAsync(long id,string status,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();
        var sql=status=="paused"
            ? "UPDATE lead_management.campaigns SET status='paused',updated_at=SYSUTCDATETIME() WHERE id=@id AND company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND status='running'; SELECT @@ROWCOUNT;"
            : """
              DECLARE @campaignChanged int;
              UPDATE campaign SET status='running',updated_at=SYSUTCDATETIME()
              FROM lead_management.campaigns campaign
              WHERE campaign.id=@id AND campaign.company_id=@companyId
                AND (@ownerUserId IS NULL OR campaign.owner_user_id=@ownerUserId) AND campaign.status='paused'
                AND EXISTS(
                    SELECT 1 FROM lead_management.campaign_mailboxes selected
                    WHERE selected.company_id=campaign.company_id AND selected.campaign_id=campaign.id
                      AND selected.is_active=1)
                AND NOT EXISTS(
                    SELECT 1
                    FROM lead_management.campaign_mailboxes selected
                    LEFT JOIN app_config.mailpool_mailboxes mailbox
                      ON mailbox.company_id=selected.company_id AND mailbox.id=selected.mailbox_id
                    WHERE selected.company_id=campaign.company_id AND selected.campaign_id=campaign.id
                      AND selected.is_active=1 AND (mailbox.id IS NULL OR mailbox.status<>'connected'));
              SET @campaignChanged=@@ROWCOUNT;
              IF @campaignChanged=1
              BEGIN
                  UPDATE message SET status='pending',lease_token=NULL,lease_until=NULL,updated_at=SYSUTCDATETIME()
                  FROM lead_management.campaign_messages message
                  WHERE message.company_id=@companyId AND message.campaign_id=@id
                    AND message.status='processing' AND message.lease_until<SYSUTCDATETIME();
                  UPDATE lead_management.campaign_messages
                  SET error_message=NULL,updated_at=SYSUTCDATETIME()
                  WHERE company_id=@companyId AND campaign_id=@id AND status='pending'
                    AND error_message='Sending mailbox credentials could not be decrypted. Reconnect the mailbox before resuming.';
              END;
              SELECT @campaignChanged;
              """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@id",id);command.Parameters.AddWithValue("@companyId",tenant.CompanyId);command.Parameters.AddWithValue("@ownerUserId",(object?)tenant.OwnerUserIdFilter??DBNull.Value);
        return Convert.ToInt32(await command.ExecuteScalarAsync(token))==1;
    }

    public async Task<bool> RunNowAsync(long id,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();
        const string sql="""
            DECLARE @now datetimeoffset=SYSUTCDATETIME(),@changed int;
            UPDATE message
            SET scheduled_at=@now,lease_token=NULL,lease_until=NULL,updated_at=@now
            FROM lead_management.campaign_messages message WITH(UPDLOCK,ROWLOCK)
            JOIN lead_management.campaign_steps step
              ON step.company_id=message.company_id AND step.id=message.step_id
            JOIN lead_management.campaigns campaign
              ON campaign.company_id=message.company_id AND campaign.id=message.campaign_id
            WHERE campaign.id=@id AND campaign.company_id=@companyId
              AND (@ownerUserId IS NULL OR campaign.owner_user_id=@ownerUserId)
              AND campaign.status='running' AND step.position=1
              AND message.status='pending' AND message.attempt_count=0
              AND message.error_message IS NULL;
            SET @changed=@@ROWCOUNT;
            IF @changed=0 BEGIN SELECT CAST(0 AS bit); RETURN; END;
            UPDATE enrollment
            SET next_send_at=@now
            FROM lead_management.campaign_enrollments enrollment
            WHERE enrollment.company_id=@companyId AND enrollment.campaign_id=@id
              AND enrollment.status='active' AND EXISTS(
                SELECT 1 FROM lead_management.campaign_messages message
                JOIN lead_management.campaign_steps step
                  ON step.company_id=message.company_id AND step.id=message.step_id
                WHERE message.company_id=enrollment.company_id
                  AND message.enrollment_id=enrollment.id AND step.position=1
                  AND message.status='pending' AND message.attempt_count=0
                  AND message.error_message IS NULL);
            UPDATE lead_management.campaigns SET updated_at=@now
            WHERE id=@id AND company_id=@companyId;
            SELECT CAST(1 AS bit);
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        try
        {
            await using var command=new SqlCommand(sql,connection,transaction);
            command.Parameters.AddWithValue("@id",id);
            command.Parameters.AddWithValue("@companyId",tenant.CompanyId);
            command.Parameters.AddWithValue("@ownerUserId",(object?)tenant.OwnerUserIdFilter??DBNull.Value);
            var changed=(bool)(await command.ExecuteScalarAsync(token)??false);
            await transaction.CommitAsync(token);return changed;
        }
        catch{await transaction.RollbackAsync(CancellationToken.None);throw;}
    }

    public async Task<bool> RestartAsync(long id, DateTimeOffset startsAt, bool scheduled, CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();
        const string sql="""
            DECLARE @now datetimeoffset=SYSUTCDATETIME();
            UPDATE lead_management.campaigns
            SET status=@status,scheduled_at=@startsAt,
                launched_at=CASE WHEN @status='running' THEN COALESCE(launched_at,@now) ELSE launched_at END,
                updated_at=@now
            WHERE id=@id AND company_id=@companyId
              AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND status='paused';
            """;
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@id",id);
        command.Parameters.AddWithValue("@companyId",tenant.CompanyId);
        command.Parameters.AddWithValue("@ownerUserId",(object?)tenant.OwnerUserIdFilter??DBNull.Value);
        command.Parameters.AddWithValue("@status",scheduled?"scheduled":"running");
        command.Parameters.AddWithValue("@startsAt",startsAt);
        return await command.ExecuteNonQueryAsync(token)==1;
    }
    public async Task<bool> StopAsync(long id,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();const string sql="""
            DECLARE @now datetimeoffset=SYSUTCDATETIME();
            UPDATE lead_management.campaigns SET status='cancelled',updated_at=@now
            WHERE id=@id AND company_id=@companyId AND owner_user_id=@userId AND status IN('draft','scheduled','running','paused');
            IF @@ROWCOUNT=0 BEGIN SELECT CAST(0 AS bit); RETURN; END;
            UPDATE lead_management.campaign_enrollments SET status='cancelled',next_send_at=NULL,stop_reason='Campaign stopped by user.',completed_at=@now
            WHERE company_id=@companyId AND campaign_id=@id AND status='active';
            UPDATE lead_management.campaign_messages SET status='cancelled',lease_token=NULL,lease_until=NULL,error_message='Campaign stopped by user.',updated_at=@now
            WHERE company_id=@companyId AND campaign_id=@id AND status IN('pending','processing');
            SELECT CAST(1 AS bit);
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        try{await using var command=new SqlCommand(sql,connection,transaction);command.Parameters.AddWithValue("@id",id);command.Parameters.AddWithValue("@companyId",tenant.CompanyId);command.Parameters.AddWithValue("@userId",tenant.UserId);var changed=(bool)(await command.ExecuteScalarAsync(token)??false);await transaction.CommitAsync(token);return changed;}
        catch{await transaction.RollbackAsync(CancellationToken.None);throw;}
    }

    public async Task<CampaignDraftResponse?> DuplicateAsync(long id,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();const string sql="""
            DECLARE @copy table(id bigint,name nvarchar(200),status varchar(20),mailbox_id uniqueidentifier,sending_timezone nvarchar(100),sending_days tinyint,sending_start_time time(0),sending_end_time time(0),daily_send_limit int,min_send_interval_seconds int,track_opens bit,track_links bit,audience_type varchar(20),created_at datetimeoffset,updated_at datetimeoffset);
            INSERT lead_management.campaigns(company_id,owner_user_id,mailbox_id,name,status,audience_type,audience_definition,sending_timezone,sending_days,sending_start_time,sending_end_time,daily_send_limit,min_send_interval_seconds,track_opens,track_links)
            OUTPUT inserted.id,inserted.name,inserted.status,inserted.mailbox_id,inserted.sending_timezone,inserted.sending_days,inserted.sending_start_time,inserted.sending_end_time,inserted.daily_send_limit,inserted.min_send_interval_seconds,inserted.track_opens,inserted.track_links,inserted.audience_type,inserted.created_at,inserted.updated_at INTO @copy
            SELECT source.company_id,@userId,source.mailbox_id,LEFT(CONCAT('Copy of ',source.name),200),'draft',source.audience_type,source.audience_definition,source.sending_timezone,source.sending_days,source.sending_start_time,source.sending_end_time,source.daily_send_limit,source.min_send_interval_seconds,source.track_opens,source.track_links
            FROM lead_management.campaigns source
            WHERE source.id=@id AND source.company_id=@companyId
              AND (@ownerUserId IS NULL OR source.owner_user_id=@ownerUserId);
            DECLARE @newId bigint=(SELECT id FROM @copy);
            INSERT lead_management.campaign_steps(company_id,campaign_id,position,delay_minutes,subject,html_body,plain_text_body,delay_mode,delay_max_minutes,send_time_start,send_time_end)
            SELECT company_id,@newId,position,delay_minutes,subject,html_body,plain_text_body,delay_mode,delay_max_minutes,send_time_start,send_time_end FROM lead_management.campaign_steps WHERE company_id=@companyId AND campaign_id=@id AND @newId IS NOT NULL;
            INSERT lead_management.campaign_mailboxes(company_id,campaign_id,mailbox_id,selection_order)
            SELECT company_id,@newId,mailbox_id,selection_order FROM lead_management.campaign_mailboxes WHERE company_id=@companyId AND campaign_id=@id AND is_active=1 AND @newId IS NOT NULL;
            SELECT id,name,status,mailbox_id,sending_timezone,sending_days,sending_start_time,sending_end_time,daily_send_limit,min_send_interval_seconds,track_opens,track_links,audience_type,created_at,updated_at FROM @copy;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        try{await using var command=new SqlCommand(sql,connection,transaction);command.Parameters.AddWithValue("@id",id);command.Parameters.AddWithValue("@companyId",tenant.CompanyId);command.Parameters.AddWithValue("@userId",tenant.UserId);command.Parameters.AddWithValue("@ownerUserId",(object?)tenant.OwnerUserIdFilter??DBNull.Value);await using var reader=await command.ExecuteReaderAsync(token);CampaignDraftResponse? copy=null;if(await reader.ReadAsync(token))copy=new(reader.GetInt64(0),reader.GetString(1),reader.GetString(2),reader.GetGuid(3),reader.GetString(4),reader.GetByte(5),reader.GetTimeSpan(6).ToString(@"hh\:mm"),reader.GetTimeSpan(7).ToString(@"hh\:mm"),reader.GetInt32(8),reader.GetInt32(9),reader.GetBoolean(10),reader.GetBoolean(11),reader.GetString(12),reader.GetFieldValue<DateTimeOffset>(13),reader.GetFieldValue<DateTimeOffset>(14));await reader.CloseAsync();await transaction.CommitAsync(token);return copy;}
        catch{await transaction.RollbackAsync(CancellationToken.None);throw;}
    }

    public async Task<CampaignDraftResponse?> CreateDraftAsync(
        CreateCampaignRequest request,
        CampaignAudienceFilters effectiveFilters,
        CancellationToken cancellationToken)
    {
        var tenant = tenantAccessor.RequireCurrent();
        var audienceDefinition = JsonSerializer.Serialize(new
        {
            audienceType = request.Audience.AudienceType,
            category = request.Audience.Category,
            categories = request.Audience.Categories,
            filters = effectiveFilters
        }, new JsonSerializerOptions(JsonSerializerDefaults.Web));
        const string sql = """
            INSERT lead_management.campaigns(
                company_id,owner_user_id,mailbox_id,name,status,audience_type,
                audience_definition,sending_timezone,sending_days,sending_start_time,sending_end_time,daily_send_limit,min_send_interval_seconds,track_opens,track_links)
            OUTPUT inserted.id,inserted.name,inserted.status,inserted.mailbox_id,
                   inserted.sending_timezone,inserted.sending_days,inserted.sending_start_time,
                   inserted.sending_end_time,inserted.daily_send_limit,inserted.min_send_interval_seconds,
                   inserted.track_opens,inserted.track_links,inserted.audience_type,inserted.created_at,inserted.updated_at
            SELECT @companyId,@ownerUserId,mailbox.id,@name,'draft',@audienceType,
                   @audienceDefinition,@sendingTimezone,@sendingDays,@sendingStartTime,@sendingEndTime,
                   @dailySendLimit,@minSendIntervalSeconds,@trackOpens,@trackLinks
            FROM app_config.mailpool_mailboxes mailbox
            WHERE mailbox.company_id=@companyId
              AND mailbox.id=@mailboxId
              AND mailbox.status='connected';
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection, transaction);
        command.Parameters.AddWithValue("@companyId", tenant.CompanyId);
        command.Parameters.AddWithValue("@ownerUserId", tenant.UserId);
        command.Parameters.AddWithValue("@mailboxId", request.MailboxIds[0]);
        command.Parameters.AddWithValue("@name", request.Name.Trim());
        command.Parameters.AddWithValue("@audienceType", request.Audience.AudienceType);
        command.Parameters.Add("@audienceDefinition", SqlDbType.NVarChar, -1).Value = audienceDefinition;
        command.Parameters.AddWithValue("@sendingTimezone", request.SendingTimezone.Trim());
        command.Parameters.AddWithValue("@sendingDays", request.SendingDays);
        command.Parameters.AddWithValue("@sendingStartTime", TimeOnly.Parse(request.SendingStartTime).ToTimeSpan());
        command.Parameters.AddWithValue("@sendingEndTime", TimeOnly.Parse(request.SendingEndTime).ToTimeSpan());
        command.Parameters.AddWithValue("@dailySendLimit", request.DailySendLimit);
        command.Parameters.AddWithValue("@minSendIntervalSeconds", request.MinSendIntervalSeconds);
        command.Parameters.AddWithValue("@trackOpens", request.TrackOpens);
        command.Parameters.AddWithValue("@trackLinks", request.TrackLinks);

        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken)) { await transaction.RollbackAsync(cancellationToken); return null; }
        var created = new CampaignDraftResponse(
            reader.GetInt64(0),
            reader.GetString(1),
            reader.GetString(2),
            reader.GetGuid(3),
            reader.GetString(4),
            reader.GetByte(5),
            reader.GetTimeSpan(6).ToString(@"hh\:mm"),
            reader.GetTimeSpan(7).ToString(@"hh\:mm"),
            reader.GetInt32(8),
            reader.GetInt32(9),
            reader.GetBoolean(10),
            reader.GetBoolean(11),
            reader.GetString(12),
            reader.GetFieldValue<DateTimeOffset>(13),
            reader.GetFieldValue<DateTimeOffset>(14));
        await reader.CloseAsync();
        const string mailboxSql = """
            INSERT lead_management.campaign_mailboxes(company_id,campaign_id,mailbox_id,selection_order)
            SELECT @companyId,@campaignId,mailbox.id,selected.[key]+1
            FROM OPENJSON(@mailboxIds) selected
            JOIN app_config.mailpool_mailboxes mailbox
              ON mailbox.id=TRY_CONVERT(uniqueidentifier,selected.value)
             AND mailbox.company_id=@companyId AND mailbox.status='connected';
            SELECT @@ROWCOUNT;
            """;
        await using var mailboxCommand = new SqlCommand(mailboxSql, connection, transaction);
        mailboxCommand.Parameters.AddWithValue("@companyId", tenant.CompanyId);
        mailboxCommand.Parameters.AddWithValue("@campaignId", created.Id);
        mailboxCommand.Parameters.Add("@mailboxIds", SqlDbType.NVarChar, -1).Value = JsonSerializer.Serialize(request.MailboxIds);
        if (Convert.ToInt32(await mailboxCommand.ExecuteScalarAsync(cancellationToken)) != request.MailboxIds.Count)
        {
            await transaction.RollbackAsync(cancellationToken);
            return null;
        }
        await transaction.CommitAsync(cancellationToken);
        return created;
    }

    public async Task<CampaignDetailsResponse?> GetAsync(long id, CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        const string sql = """
            SELECT campaign.id,campaign.name,campaign.status,campaign.mailbox_id,campaign.sending_timezone,
                   campaign.sending_days,campaign.sending_start_time,campaign.sending_end_time,campaign.daily_send_limit,
                   campaign.min_send_interval_seconds,campaign.track_opens,campaign.track_links,campaign.audience_type,
                   campaign.created_at,campaign.updated_at,campaign.audience_definition,
                   (SELECT COUNT(*) FROM lead_management.campaign_messages message
                    WHERE message.company_id=campaign.company_id AND message.campaign_id=campaign.id
                      AND (message.status='sent' AND message.sent_at>=CONVERT(date,SYSUTCDATETIME())
                        OR message.status='processing' AND message.lease_until>=SYSUTCDATETIME())),
                   CASE WHEN campaign.status='paused' THEN
                       (SELECT TOP(1) message.error_message
                        FROM lead_management.campaign_messages message
                        WHERE message.company_id=campaign.company_id AND message.campaign_id=campaign.id
                          AND message.status='pending' AND message.error_message IS NOT NULL
                          AND message.error_message<>'Sending mailbox credentials could not be decrypted. Reconnect the mailbox before resuming.'
                        ORDER BY message.updated_at DESC,message.id DESC)
                   END
            FROM lead_management.campaigns campaign
            WHERE campaign.id=@id AND campaign.company_id=@companyId;

            SELECT id,position,delay_minutes,subject,html_body,plain_text_body,delay_mode,delay_max_minutes,send_time_start,send_time_end
            FROM lead_management.campaign_steps
            WHERE campaign_id=@id AND company_id=@companyId
            ORDER BY position;

            SELECT mailbox_id
            FROM lead_management.campaign_mailboxes
            WHERE campaign_id=@id AND company_id=@companyId AND is_active=1
            ORDER BY selection_order;

            SELECT prospect.id,prospect.display_id,prospect.name,prospect.type,prospect.normalized_email,
                   prospect.address,prospect.zipcode,prospect.status,prospect.source_job_id,
                   enrollment.status,enrollment.current_step,
                   COUNT(DISTINCT message.id),COUNT(DISTINCT CASE WHEN message.status='sent' THEN message.id END),MAX(message.sent_at),
                   COUNT(DISTINCT CASE WHEN tracking.event_type='open' THEN tracking.id END),COUNT(DISTINCT CASE WHEN tracking.event_type='click' THEN tracking.id END),
                   COALESCE(MAX(CASE WHEN tracking.event_type='open' THEN tracking.occurred_at END),MAX(message.sent_at),enrollment.created_at),COALESCE(mailbox.email_address,'Unassigned'),
                   MAX(suppression.feedback_code),MAX(suppression.feedback_text),prospect.custom_fields
            FROM lead_management.campaign_enrollments enrollment
            JOIN lead_management.prospects prospect
              ON prospect.company_id=enrollment.company_id AND prospect.id=enrollment.prospect_id
            LEFT JOIN lead_management.campaign_messages message
              ON message.company_id=enrollment.company_id AND message.enrollment_id=enrollment.id
            LEFT JOIN lead_management.campaign_tracking_events tracking
              ON tracking.company_id=message.company_id AND tracking.message_id=message.id
            LEFT JOIN app_config.mailpool_mailboxes mailbox
              ON mailbox.company_id=enrollment.company_id AND mailbox.id=enrollment.mailbox_id
            LEFT JOIN lead_management.unsubscribe_emails suppression
              ON suppression.company_id=enrollment.company_id AND suppression.prospect_id=enrollment.prospect_id
             AND suppression.campaign_id=enrollment.campaign_id AND suppression.resubscribed_at IS NULL
            WHERE enrollment.campaign_id=@id AND enrollment.company_id=@companyId
            GROUP BY prospect.id,prospect.display_id,prospect.name,prospect.type,prospect.normalized_email,
                     prospect.address,prospect.zipcode,prospect.status,prospect.source_job_id,prospect.custom_fields,
                     enrollment.status,enrollment.current_step,enrollment.created_at,mailbox.email_address
            ORDER BY prospect.name,prospect.id;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@id", id);
        command.Parameters.AddWithValue("@companyId", tenant.CompanyId);
        await using var reader = await command.ExecuteReaderAsync(token);
        if (!await reader.ReadAsync(token)) return null;
        var storedAudience=JsonSerializer.Deserialize<StoredAudience>(reader.GetString(15),new JsonSerializerOptions(JsonSerializerDefaults.Web))??new(reader.GetString(12),null,null,null);
        var details = new CampaignDetailsResponse(
            reader.GetInt64(0), reader.GetString(1), reader.GetString(2), reader.GetGuid(3), [],
            reader.GetString(4), reader.GetByte(5), reader.GetTimeSpan(6).ToString(@"hh\:mm"),
            reader.GetTimeSpan(7).ToString(@"hh\:mm"), reader.GetInt32(8), reader.GetInt32(16), reader.GetInt32(9), reader.GetBoolean(10), reader.GetBoolean(11), reader.GetString(12),
            reader.GetFieldValue<DateTimeOffset>(13), reader.GetFieldValue<DateTimeOffset>(14),
            new(storedAudience.AudienceType,storedAudience.Category,storedAudience.Filters,storedAudience.Categories), [], [], [],
            reader.IsDBNull(17)?null:reader.GetString(17));
        if (!await reader.NextResultAsync(token)) return details;
        var steps = new List<CampaignStepResponse>();
        while (await reader.ReadAsync(token))
            steps.Add(new(reader.GetInt64(0), reader.GetByte(1), reader.GetInt32(2),
                reader.GetString(3), reader.GetString(4), reader.GetString(5), reader.GetString(6),
                reader.IsDBNull(7) ? null : reader.GetInt32(7),
                reader.IsDBNull(8) ? null : reader.GetTimeSpan(8).ToString(@"hh\:mm"),
                reader.IsDBNull(9) ? null : reader.GetTimeSpan(9).ToString(@"hh\:mm")));
        if (!await reader.NextResultAsync(token)) return details with { Steps = steps, MailboxIds = [details.MailboxId] };
        var mailboxIds = new List<Guid>();
        while (await reader.ReadAsync(token)) mailboxIds.Add(reader.GetGuid(0));
        if (!await reader.NextResultAsync(token))
            return details with { Steps = steps, MailboxIds = mailboxIds.Count == 0 ? [details.MailboxId] : mailboxIds };
        var enrolledProspects=new List<CampaignAudienceProspectResponse>();
        var recipientStatuses=new List<CampaignRecipientStatusResponse>();
        while(await reader.ReadAsync(token)) {
            var prospect=new CampaignAudienceProspectResponse(
                reader.GetInt64(0),reader.GetString(1),reader.GetString(2),reader.GetString(3),reader.GetString(4),
                reader.IsDBNull(5)?null:reader.GetString(5),reader.IsDBNull(6)?null:reader.GetString(6),reader.GetString(7),
                reader.IsDBNull(8)?null:reader.GetGuid(8),
                reader.IsDBNull(20)?null:JsonSerializer.Deserialize<Dictionary<string,string>>(reader.GetString(20)));
            enrolledProspects.Add(prospect);
            recipientStatuses.Add(new(prospect, reader.GetString(9), reader.GetByte(10), reader.GetInt32(11), reader.GetInt32(12),
                reader.IsDBNull(13)?null:reader.GetFieldValue<DateTimeOffset>(13), reader.GetInt32(14), reader.GetInt32(15),
                reader.GetFieldValue<DateTimeOffset>(16), reader.GetString(17),reader.IsDBNull(18)?null:reader.GetString(18),reader.IsDBNull(19)?null:reader.GetString(19)));
        }
        return details with { Steps = steps, MailboxIds = mailboxIds.Count == 0 ? [details.MailboxId] : mailboxIds, EnrolledProspects=enrolledProspects, RecipientStatuses=recipientStatuses };
    }

    public async Task<DailyEmailUsageResponse> GetDailyEmailUsageAsync(CancellationToken token)
    {
        const string sql = """
            SELECT
                (SELECT COUNT_BIG(*)
                 FROM lead_management.campaign_messages message
                 WHERE message.company_id=company.id
                   AND ((message.status='sent' AND message.sent_at>=CONVERT(date,SYSUTCDATETIME()))
                     OR (message.status='processing' AND message.lease_until>=SYSUTCDATETIME()))),
                company.daily_email_limit
            FROM auth.companies company
            WHERE company.id=@companyId;
            """;
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",tenantAccessor.RequireCurrent().CompanyId);
        await using var reader=await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token)
            ? new DailyEmailUsageResponse(reader.GetInt64(0),reader.GetInt32(1))
            : new DailyEmailUsageResponse(0,0);
    }
    public async Task<CampaignDetailsResponse?> UpdateAsync(
        long id, UpdateCampaignRequest request, CampaignAudienceFilters? effectiveFilters,
        bool canReassignMailboxes, CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var transaction = await connection.BeginTransactionAsync(token);
        const string updateSql = """
            UPDATE campaign SET name=@name,mailbox_id=mailbox.id,sending_timezone=@timezone,
                sending_days=@sendingDays,sending_start_time=@sendingStartTime,sending_end_time=@sendingEndTime,
                daily_send_limit=@dailySendLimit,
                min_send_interval_seconds=@minSendIntervalSeconds,
                track_opens=@trackOpens,track_links=@trackLinks,
                audience_type=COALESCE(@audienceType,campaign.audience_type),
                audience_definition=COALESCE(@audienceDefinition,campaign.audience_definition),
                status=CASE WHEN campaign.status IN ('completed','cancelled') THEN 'paused' ELSE campaign.status END,
                updated_at=SYSUTCDATETIME()
            FROM lead_management.campaigns campaign
            JOIN app_config.mailpool_mailboxes mailbox
              ON mailbox.id=@mailboxId AND mailbox.company_id=campaign.company_id
             AND (mailbox.status='connected' OR (campaign.status='paused' AND mailbox.id=campaign.mailbox_id))
            WHERE campaign.id=@id AND campaign.company_id=@companyId
              AND campaign.status IN ('draft','paused','completed','cancelled');
            """;
        await using (var update = new SqlCommand(updateSql, connection, (SqlTransaction)transaction))
        {
            update.Parameters.AddWithValue("@id", id);
            update.Parameters.AddWithValue("@companyId", tenant.CompanyId);
            update.Parameters.AddWithValue("@userId", tenant.UserId);
            update.Parameters.AddWithValue("@name", request.Name.Trim());
            update.Parameters.AddWithValue("@mailboxId", request.MailboxIds[0]);
            update.Parameters.AddWithValue("@timezone", request.SendingTimezone.Trim());
            update.Parameters.AddWithValue("@sendingDays", request.SendingDays);
            update.Parameters.AddWithValue("@sendingStartTime", TimeOnly.Parse(request.SendingStartTime).ToTimeSpan());
            update.Parameters.AddWithValue("@sendingEndTime", TimeOnly.Parse(request.SendingEndTime).ToTimeSpan());
            update.Parameters.AddWithValue("@dailySendLimit", request.DailySendLimit);
            update.Parameters.AddWithValue("@minSendIntervalSeconds", request.MinSendIntervalSeconds);
            update.Parameters.AddWithValue("@trackOpens", request.TrackOpens);
            update.Parameters.AddWithValue("@trackLinks", request.TrackLinks);
            update.Parameters.AddWithValue("@audienceType",(object?)request.Audience?.AudienceType??DBNull.Value);
            update.Parameters.Add("@audienceDefinition",SqlDbType.NVarChar,-1).Value=request.Audience is null?DBNull.Value:JsonSerializer.Serialize(new{audienceType=request.Audience.AudienceType,category=request.Audience.Category,categories=request.Audience.Categories,filters=effectiveFilters},new JsonSerializerOptions(JsonSerializerDefaults.Web));
            if (await update.ExecuteNonQueryAsync(token) != 1)
            {
                await transaction.RollbackAsync(token);
                return null;
            }
        }
        const string replaceMailboxesSql = """
            DECLARE @selected table(mailbox_id uniqueidentifier PRIMARY KEY,selection_order int NOT NULL);
            INSERT @selected(mailbox_id,selection_order)
            SELECT mailbox.id,selected.[key]+1
            FROM OPENJSON(@mailboxIds) selected
            JOIN app_config.mailpool_mailboxes mailbox
              ON mailbox.id=TRY_CONVERT(uniqueidentifier,selected.value)
             AND mailbox.company_id=@companyId
             AND (mailbox.status='connected' OR EXISTS(
                 SELECT 1 FROM lead_management.campaign_mailboxes currentSelection
                 WHERE currentSelection.company_id=@companyId AND currentSelection.campaign_id=@campaignId
                   AND currentSelection.mailbox_id=mailbox.id AND currentSelection.is_active=1));

            DECLARE @selectedCount int=@@ROWCOUNT,@campaignStatus varchar(20),@hasUnavailableMailbox bit=0;
            SELECT @campaignStatus=status FROM lead_management.campaigns
            WHERE company_id=@companyId AND id=@campaignId;
            IF EXISTS(
                SELECT 1
                FROM lead_management.campaign_mailboxes currentSelection
                LEFT JOIN app_config.mailpool_mailboxes mailbox
                  ON mailbox.company_id=currentSelection.company_id AND mailbox.id=currentSelection.mailbox_id
                 AND mailbox.status='connected'
                WHERE currentSelection.company_id=@companyId AND currentSelection.campaign_id=@campaignId
                  AND currentSelection.is_active=1 AND mailbox.id IS NULL)
                SET @hasUnavailableMailbox=1;

            IF @campaignStatus='paused' AND @canReassign=0 AND @hasUnavailableMailbox=0
               AND (EXISTS(
                    SELECT mailbox_id FROM lead_management.campaign_mailboxes WHERE company_id=@companyId AND campaign_id=@campaignId AND is_active=1
                    EXCEPT SELECT mailbox_id FROM @selected)
                 OR EXISTS(
                    SELECT mailbox_id FROM @selected
                    EXCEPT SELECT mailbox_id FROM lead_management.campaign_mailboxes WHERE company_id=@companyId AND campaign_id=@campaignId AND is_active=1))
            BEGIN
                SELECT -1;
                RETURN;
            END;

            UPDATE lead_management.campaign_mailboxes
            SET selection_order=selection_order+1000000
            WHERE company_id=@companyId AND campaign_id=@campaignId;

            INSERT lead_management.campaign_mailboxes(company_id,campaign_id,mailbox_id,selection_order,is_active)
            SELECT @companyId,@campaignId,selected.mailbox_id,selected.selection_order,1
            FROM @selected selected
            WHERE NOT EXISTS(
                SELECT 1 FROM lead_management.campaign_mailboxes existing
                WHERE existing.company_id=@companyId AND existing.campaign_id=@campaignId
                  AND existing.mailbox_id=selected.mailbox_id);

            UPDATE existing SET selection_order=selected.selection_order,is_active=1
            FROM lead_management.campaign_mailboxes existing
            JOIN @selected selected ON selected.mailbox_id=existing.mailbox_id
            WHERE existing.company_id=@companyId AND existing.campaign_id=@campaignId;

            UPDATE existing SET is_active=0
            FROM lead_management.campaign_mailboxes existing
            WHERE existing.company_id=@companyId AND existing.campaign_id=@campaignId
              AND NOT EXISTS(SELECT 1 FROM @selected selected WHERE selected.mailbox_id=existing.mailbox_id);

            IF @campaignStatus='paused' AND (@canReassign=1 OR @hasUnavailableMailbox=1)
                UPDATE enrollment SET mailbox_id=NULL
                FROM lead_management.campaign_enrollments enrollment
                JOIN lead_management.campaign_mailboxes removed
                  ON removed.company_id=enrollment.company_id
                 AND removed.campaign_id=enrollment.campaign_id
                 AND removed.mailbox_id=enrollment.mailbox_id
                 AND removed.is_active=0
                WHERE enrollment.company_id=@companyId AND enrollment.campaign_id=@campaignId
                  AND NOT EXISTS(
                    SELECT 1 FROM lead_management.campaign_messages message
                    WHERE message.company_id=enrollment.company_id AND message.enrollment_id=enrollment.id
                      AND message.status='sent')
                  AND NOT EXISTS(
                    SELECT 1 FROM lead_management.campaign_messages message
                    WHERE message.company_id=enrollment.company_id AND message.enrollment_id=enrollment.id
                      AND message.status='processing');

            IF @campaignStatus='draft'
                DELETE existing
                FROM lead_management.campaign_mailboxes existing
                WHERE existing.company_id=@companyId AND existing.campaign_id=@campaignId
                  AND existing.is_active=0;
            SELECT @selectedCount;
            """;
        await using (var replace = new SqlCommand(replaceMailboxesSql, connection, (SqlTransaction)transaction))
        {
            replace.Parameters.AddWithValue("@companyId", tenant.CompanyId);
            replace.Parameters.AddWithValue("@campaignId", id);
            replace.Parameters.AddWithValue("@canReassign", canReassignMailboxes);
            replace.Parameters.Add("@mailboxIds", SqlDbType.NVarChar, -1).Value = JsonSerializer.Serialize(request.MailboxIds);
            if (Convert.ToInt32(await replace.ExecuteScalarAsync(token)) != request.MailboxIds.Count)
            {
                await transaction.RollbackAsync(token);
                return null;
            }
        }
        await using (var delete = new SqlCommand(
            """
            DELETE step
            FROM lead_management.campaign_steps step
            WHERE step.campaign_id=@id AND step.company_id=@companyId
              AND step.position>@stepCount
              AND NOT EXISTS (SELECT 1 FROM lead_management.campaign_messages message WHERE message.step_id=step.id);
            """,
            connection, (SqlTransaction)transaction))
        {
            delete.Parameters.AddWithValue("@id", id);
            delete.Parameters.AddWithValue("@companyId", tenant.CompanyId);
            delete.Parameters.AddWithValue("@stepCount", request.Steps.Count);
            await delete.ExecuteNonQueryAsync(token);
        }
        const string upsertSql = """
            UPDATE step SET delay_minutes=@delay,subject=@subject,html_body=@html,plain_text_body=@plain,
                delay_mode=@delayMode,delay_max_minutes=@delayMax,send_time_start=@sendTimeStart,send_time_end=@sendTimeEnd,updated_at=SYSUTCDATETIME()
            FROM lead_management.campaign_steps step
            WHERE step.company_id=@companyId AND step.campaign_id=@campaignId AND step.position=@position;
            IF @@ROWCOUNT=0
                INSERT lead_management.campaign_steps(
                    company_id,campaign_id,position,delay_minutes,subject,html_body,plain_text_body,delay_mode,delay_max_minutes,send_time_start,send_time_end)
                VALUES(@companyId,@campaignId,@position,@delay,@subject,@html,@plain,@delayMode,@delayMax,@sendTimeStart,@sendTimeEnd);
            """;
        for (var index = 0; index < request.Steps.Count; index++)
        {
            var step = request.Steps[index];
            await using var insert = new SqlCommand(upsertSql, connection, (SqlTransaction)transaction);
            insert.Parameters.AddWithValue("@companyId", tenant.CompanyId);
            insert.Parameters.AddWithValue("@campaignId", id);
            insert.Parameters.AddWithValue("@position", index + 1);
            insert.Parameters.AddWithValue("@delay", step.DelayMinutes);
            insert.Parameters.AddWithValue("@delayMode", step.DelayMode);
            insert.Parameters.AddWithValue("@delayMax", (object?)step.DelayMaxMinutes ?? DBNull.Value);
            insert.Parameters.AddWithValue("@sendTimeStart", TimeOnly.TryParse(step.SendTimeStart, out var sendTimeStart) ? sendTimeStart.ToTimeSpan() : DBNull.Value);
            insert.Parameters.AddWithValue("@sendTimeEnd", TimeOnly.TryParse(step.SendTimeEnd, out var sendTimeEnd) ? sendTimeEnd.ToTimeSpan() : DBNull.Value);
            insert.Parameters.AddWithValue("@subject", step.Subject.Trim());
            insert.Parameters.Add("@html", SqlDbType.NVarChar, -1).Value = step.HtmlBody;
            insert.Parameters.Add("@plain", SqlDbType.NVarChar, -1).Value = step.PlainTextBody;
            await insert.ExecuteNonQueryAsync(token);
        }
        if(request.Audience?.Filters?.ProspectIds is { } selectedProspectIds)
        {
            const string reconcileSql="""
                IF (SELECT status FROM lead_management.campaigns WHERE company_id=@companyId AND id=@campaignId)='paused'
                BEGIN
                    DECLARE @now datetimeoffset=SYSUTCDATETIME(),@firstStepId bigint,@firstDelay int;
                    DECLARE @selected table(prospect_id bigint PRIMARY KEY);
                    DECLARE @newEnrollments table(id bigint PRIMARY KEY);
                    INSERT @selected(prospect_id)
                    SELECT DISTINCT CONVERT(bigint,[value]) FROM OPENJSON(@prospectIds);
                    SELECT TOP(1) @firstStepId=id,@firstDelay=delay_minutes
                    FROM lead_management.campaign_steps
                    WHERE company_id=@companyId AND campaign_id=@campaignId ORDER BY position;

                    UPDATE message SET status='cancelled',lease_token=NULL,lease_until=NULL,
                        error_message='Removed from the paused campaign audience.',updated_at=@now
                    FROM lead_management.campaign_messages message
                    JOIN lead_management.campaign_enrollments enrollment
                      ON enrollment.company_id=message.company_id AND enrollment.campaign_id=message.campaign_id
                     AND enrollment.id=message.enrollment_id
                    WHERE enrollment.company_id=@companyId AND enrollment.campaign_id=@campaignId
                      AND enrollment.status='active' AND message.status IN('pending','processing')
                      AND NOT EXISTS(SELECT 1 FROM @selected selected WHERE selected.prospect_id=enrollment.prospect_id);
                    UPDATE enrollment SET status='cancelled',next_send_at=NULL,
                        stop_reason='Removed from the paused campaign audience.',completed_at=@now
                    FROM lead_management.campaign_enrollments enrollment
                    WHERE enrollment.company_id=@companyId AND enrollment.campaign_id=@campaignId
                      AND enrollment.status='active'
                      AND NOT EXISTS(SELECT 1 FROM @selected selected WHERE selected.prospect_id=enrollment.prospect_id);

                    UPDATE enrollment SET status='active',
                        next_send_at=COALESCE((SELECT MIN(CASE WHEN message.scheduled_at<@now THEN @now ELSE message.scheduled_at END)
                            FROM lead_management.campaign_messages message
                            WHERE message.company_id=enrollment.company_id AND message.enrollment_id=enrollment.id
                              AND message.status='cancelled' AND message.error_message='Removed from the paused campaign audience.'),@now),
                        stop_reason=NULL,completed_at=NULL
                    FROM lead_management.campaign_enrollments enrollment
                    JOIN @selected selected ON selected.prospect_id=enrollment.prospect_id
                    WHERE enrollment.company_id=@companyId AND enrollment.campaign_id=@campaignId
                      AND enrollment.status='cancelled'
                      AND enrollment.stop_reason='Removed from the paused campaign audience.'
                      AND NOT EXISTS(SELECT 1 FROM lead_management.campaign_enrollments active
                          WHERE active.company_id=enrollment.company_id AND active.prospect_id=enrollment.prospect_id
                            AND active.status='active' AND active.id<>enrollment.id);
                    UPDATE message SET status='pending',scheduled_at=CASE WHEN message.scheduled_at<@now THEN @now ELSE message.scheduled_at END,
                        attempt_count=0,failed_at=NULL,error_message=NULL,lease_token=NULL,lease_until=NULL,updated_at=@now
                    FROM lead_management.campaign_messages message
                    JOIN lead_management.campaign_enrollments enrollment
                      ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
                    WHERE enrollment.company_id=@companyId AND enrollment.campaign_id=@campaignId
                      AND enrollment.status='active' AND message.status='cancelled'
                      AND message.error_message='Removed from the paused campaign audience.';

                    INSERT lead_management.campaign_enrollments(
                        company_id,campaign_id,prospect_id,status,current_step,next_send_at)
                    OUTPUT inserted.id INTO @newEnrollments(id)
                    SELECT @companyId,@campaignId,prospect.id,'active',0,DATEADD(minute,@firstDelay,@now)
                    FROM @selected selected
                    JOIN lead_management.prospects prospect
                      ON prospect.company_id=@companyId AND prospect.id=selected.prospect_id
                    WHERE NULLIF(LTRIM(RTRIM(prospect.normalized_email)),'') IS NOT NULL
                      AND prospect.email_opted_out=0
                      AND NOT EXISTS(SELECT 1 FROM lead_management.unsubscribe_emails suppression
                          WHERE suppression.company_id=@companyId
                            AND suppression.email=prospect.normalized_email COLLATE DATABASE_DEFAULT
                            AND suppression.resubscribed_at IS NULL)
                      AND NOT EXISTS(SELECT 1 FROM lead_management.campaign_enrollments existing
                          WHERE existing.company_id=@companyId AND existing.campaign_id=@campaignId
                            AND existing.prospect_id=prospect.id)
                      AND NOT EXISTS(SELECT 1 FROM lead_management.campaign_enrollments active
                          WHERE active.company_id=@companyId AND active.prospect_id=prospect.id AND active.status='active');
                    INSERT lead_management.campaign_messages(
                        company_id,campaign_id,enrollment_id,step_id,status,scheduled_at)
                    SELECT @companyId,@campaignId,enrollment.id,@firstStepId,'pending',DATEADD(minute,@firstDelay,@now)
                    FROM @newEnrollments enrollment;

                    IF (SELECT COUNT(*) FROM @selected)<>
                       (SELECT COUNT(*) FROM lead_management.campaign_enrollments enrollment
                        JOIN @selected selected ON selected.prospect_id=enrollment.prospect_id
                        WHERE enrollment.company_id=@companyId AND enrollment.campaign_id=@campaignId)
                      THROW 51016,'One or more selected prospects are no longer eligible. Refresh the campaign audience and try again.',1;
                END;
                """;
            await using var reconcile=new SqlCommand(reconcileSql,connection,(SqlTransaction)transaction);
            reconcile.Parameters.AddWithValue("@companyId",tenant.CompanyId);
            reconcile.Parameters.AddWithValue("@campaignId",id);
            reconcile.Parameters.Add("@prospectIds",SqlDbType.NVarChar,-1).Value=JsonSerializer.Serialize(selectedProspectIds);
            await reconcile.ExecuteNonQueryAsync(token);
        }
        await transaction.CommitAsync(token);
        return await GetAsync(id, token);
    }

    public async Task<bool> DeleteAsync(long id, CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        const string sql = """
            SET XACT_ABORT ON;
            BEGIN TRANSACTION;

            IF NOT EXISTS(
                SELECT 1
                FROM lead_management.campaigns WITH(UPDLOCK,HOLDLOCK)
                WHERE id=@id AND company_id=@companyId AND owner_user_id=@userId)
            BEGIN
                ROLLBACK TRANSACTION;
                SELECT 0;
                RETURN;
            END;

            DELETE FROM lead_management.campaign_tracking_events
            WHERE campaign_id=@id AND company_id=@companyId;

            DELETE FROM lead_management.campaign_messages
            WHERE campaign_id=@id AND company_id=@companyId;

            DELETE FROM lead_management.campaign_enrollments
            WHERE campaign_id=@id AND company_id=@companyId;

            DELETE FROM lead_management.campaign_mailboxes
            WHERE campaign_id=@id AND company_id=@companyId;

            DELETE FROM lead_management.campaign_steps
            WHERE campaign_id=@id AND company_id=@companyId;

            DELETE FROM lead_management.campaigns
            WHERE id=@id AND company_id=@companyId AND owner_user_id=@userId;

            DECLARE @deleted int=@@ROWCOUNT;
            COMMIT TRANSACTION;
            SELECT @deleted;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@id", id);
        command.Parameters.AddWithValue("@companyId", tenant.CompanyId);
        command.Parameters.AddWithValue("@userId", tenant.UserId);
        return Convert.ToInt32(await command.ExecuteScalarAsync(token)) == 1;
    }
    public async Task<CampaignTestMessage?> GetTestMessageAsync(
        long id, int position, CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        const string sql = """
            SELECT campaign.mailbox_id,step.subject,step.html_body,step.plain_text_body
            FROM lead_management.campaigns campaign
            JOIN lead_management.campaign_steps step
              ON step.company_id=campaign.company_id AND step.campaign_id=campaign.id
            WHERE campaign.id=@id AND campaign.company_id=@companyId
              AND (@ownerUserId IS NULL OR campaign.owner_user_id=@ownerUserId)
              AND step.position=@position;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@id", id);
        command.Parameters.AddWithValue("@companyId", tenant.CompanyId);
        command.Parameters.AddWithValue("@ownerUserId", (object?)tenant.OwnerUserIdFilter ?? DBNull.Value);
        command.Parameters.AddWithValue("@position", position);
        await using var reader = await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token)
            ? new(reader.GetGuid(0), reader.GetString(1), reader.GetString(2), reader.GetString(3))
            : null;
    }

    public async Task<CampaignLaunchResult> LaunchAsync(long id, DateTimeOffset startsAt, bool scheduled, CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(
            IsolationLevel.Serializable, token);

        const string campaignSql = """
            SELECT campaign.name,campaign.status,campaign.audience_definition,mailbox.status
            FROM lead_management.campaigns campaign WITH (UPDLOCK,HOLDLOCK)
            JOIN app_config.mailpool_mailboxes mailbox
              ON mailbox.company_id=campaign.company_id AND mailbox.id=campaign.mailbox_id
            WHERE campaign.id=@id AND campaign.company_id=@companyId
              AND (@ownerUserId IS NULL OR campaign.owner_user_id=@ownerUserId);

            SELECT COUNT_BIG(*)
            FROM lead_management.campaign_steps
            WHERE campaign_id=@id AND company_id=@companyId;

            SELECT TOP (1) id,delay_minutes
            FROM lead_management.campaign_steps
            WHERE campaign_id=@id AND company_id=@companyId
            ORDER BY position;
            """;

        string name;
        StoredAudience audience;
        long firstStepId;
        int firstDelayMinutes;
        int emailCount;
        await using (var command = new SqlCommand(campaignSql, connection, transaction))
        {
            command.Parameters.AddWithValue("@id", id);
            command.Parameters.AddWithValue("@companyId", tenant.CompanyId);
            command.Parameters.AddWithValue("@ownerUserId", (object?)tenant.OwnerUserIdFilter ?? DBNull.Value);
            await using var reader = await command.ExecuteReaderAsync(token);
            if (!await reader.ReadAsync(token))
            {
                return new(null, "The campaign draft was not found.", true);
            }

            name = reader.GetString(0);
            if (!string.Equals(reader.GetString(1), "draft", StringComparison.OrdinalIgnoreCase))
            {
                return new(null, "This campaign has already been launched or is no longer a draft.");
            }
            if (!string.Equals(reader.GetString(3), "connected", StringComparison.OrdinalIgnoreCase))
            {
                return new(null, "Reconnect the sending mailbox before launching.");
            }
            try
            {
                audience = JsonSerializer.Deserialize<StoredAudience>(
                    reader.GetString(2), new JsonSerializerOptions(JsonSerializerDefaults.Web))
                    ?? throw new JsonException();
            }
            catch (JsonException)
            {
                return new(null, "The saved audience is invalid. Recreate the campaign draft.");
            }

            if (!await reader.NextResultAsync(token) || !await reader.ReadAsync(token))
            {
                return new(null, "Add between one and five complete emails before launching.");
            }
            emailCount = checked((int)reader.GetInt64(0));
            if (emailCount is < 1 or > 5)
                return new(null, "Add between one and five complete emails before launching.");
            if (!await reader.NextResultAsync(token) || !await reader.ReadAsync(token))
            {
                return new(null, "The first campaign email was not found.");
            }
            firstStepId = reader.GetInt64(0);
            firstDelayMinutes = reader.GetInt32(1);
        }

        var filters = audience.Filters ?? new();
        const string audienceSql = """
            SELECT p.id,
                CASE
                    WHEN p.normalized_email IS NULL OR LTRIM(RTRIM(p.normalized_email))='' THEN 'invalid'
                    WHEN p.email_opted_out=1 OR EXISTS (
                        SELECT 1 FROM lead_management.unsubscribe_emails suppression
                        WHERE suppression.company_id=p.company_id
                          AND suppression.email=p.normalized_email COLLATE DATABASE_DEFAULT
                          AND suppression.resubscribed_at IS NULL
                    ) THEN 'unsubscribed'
                    WHEN EXISTS (
                        SELECT 1 FROM lead_management.campaign_enrollments enrollment
                        WHERE enrollment.company_id=p.company_id
                          AND enrollment.prospect_id=p.id AND enrollment.status='active'
                    ) THEN 'already_enrolled'
                    ELSE 'eligible'
                END eligibility
            INTO #launch_audience
            FROM lead_management.prospects p
            WHERE p.company_id=@companyId
              AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId)
              AND (@status IS NULL OR p.status=@status)
              AND ((@types IS NULL AND (@type IS NULL OR p.type=@type))
                OR (@types IS NOT NULL AND p.type IN (SELECT [value] FROM OPENJSON(@types))))
              AND (@prospectIds IS NULL OR p.id IN (SELECT CONVERT(bigint,[value]) FROM OPENJSON(@prospectIds)))
              AND (@search IS NULL
                OR (@field='all' AND (
                    p.name LIKE @search OR p.normalized_email LIKE @search
                    OR p.phone LIKE @search OR p.type LIKE @search
                    OR p.address LIKE @search OR p.zipcode LIKE @search))
                OR (@field='id' AND (
                    p.display_id LIKE @search OR CONVERT(varchar(30),p.id) LIKE @search))
                OR (@field='name' AND p.name LIKE @search)
                OR (@field='zipcode' AND p.zipcode LIKE @search)
                OR (@field='email' AND p.normalized_email=@search))
              AND (@createdFrom IS NULL OR p.created_at>=@createdFrom)
              AND (@createdTo IS NULL OR p.created_at<DATEADD(day,1,@createdTo))
              AND (@updatedFrom IS NULL OR p.updated_at>=@updatedFrom)
              AND (@updatedTo IS NULL OR p.updated_at<DATEADD(day,1,@updatedTo));

            SELECT
                COUNT_BIG(CASE WHEN eligibility='eligible' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='invalid' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='unsubscribed' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='already_enrolled' THEN 1 END)
            FROM #launch_audience;

            SELECT id
            FROM #launch_audience
            WHERE eligibility='eligible';
            """;

        long eligibleCount;
        var eligibleProspectIds=new List<long>();
        CampaignAudienceExclusionsResponse exclusions;
        await using (var command = new SqlCommand(audienceSql, connection, transaction))
        {
            AddAudienceParameters(command, tenant.CompanyId, filters);
            await using var reader = await command.ExecuteReaderAsync(token);
            await reader.ReadAsync(token);
            eligibleCount = reader.GetInt64(0);
            exclusions = new(reader.GetInt64(1), reader.GetInt64(2), reader.GetInt64(3));
            await reader.NextResultAsync(token);
            while(await reader.ReadAsync(token))eligibleProspectIds.Add(reader.GetInt64(0));
        }
        if (eligibleCount == 0)
        {
            await transaction.RollbackAsync(token);
            return new(null, "No eligible prospects remain. Review the audience before launching.");
        }
        if(eligibleCount>CampaignLimits.MaxAudienceSize)
        {
            await transaction.RollbackAsync(token);
            return new(null,$"Campaigns can include at most {CampaignLimits.MaxAudienceSize:N0} prospects. Narrow the audience and try again.");
        }

        var requestedAt = DateTimeOffset.UtcNow;
        var launchedAt = startsAt;
        var launchStatus = scheduled ? "scheduled" : "running";
        var metadata = JsonSerializer.Serialize(new
        {
            campaignId = id,
            eligibleCount,
            emailCount
        }, new JsonSerializerOptions(JsonSerializerDefaults.Web));
        const string launchSql = """
            DECLARE @enrolled table(id bigint NOT NULL,prospect_id bigint NOT NULL);

            ;WITH audience AS (
                SELECT id
                FROM OPENJSON(@prospectIds) WITH(id bigint '$')
            )

            INSERT lead_management.campaign_enrollments(
                company_id,campaign_id,prospect_id,status,current_step,next_send_at)
            OUTPUT inserted.id,inserted.prospect_id INTO @enrolled(id,prospect_id)
            SELECT @companyId,@campaignId,audience.id,'active',0,
                   DATEADD(minute,@firstDelay,@launchedAt)
            FROM audience;

            INSERT lead_management.campaign_messages(
                company_id,campaign_id,enrollment_id,step_id,status,scheduled_at)
            SELECT @companyId,@campaignId,enrolled.id,@firstStepId,'pending',
                   DATEADD(minute,@firstDelay,@launchedAt)
            FROM @enrolled enrolled;

            UPDATE lead_management.campaigns
            SET status=@launchStatus,scheduled_at=@launchedAt,
                launched_at=CASE WHEN @launchStatus='running' THEN @launchedAt ELSE NULL END,
                updated_at=@requestedAt
            WHERE id=@campaignId AND company_id=@companyId
              AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND status='draft';

            INSERT lead_management.activity_logs(
                company_id,owner_user_id,event_type,source,new_status,message,actor,metadata)
            VALUES(@companyId,@userId,'campaign_launched','Campaigns',@activityStatus,
                @message,@actor,@metadata);
            """;
        try
        {
            await using var command = new SqlCommand(launchSql, connection, transaction);
            command.Parameters.AddWithValue("@companyId", tenant.CompanyId);
            command.Parameters.AddWithValue("@userId", tenant.UserId);
            command.Parameters.AddWithValue("@ownerUserId", (object?)tenant.OwnerUserIdFilter ?? DBNull.Value);
            command.Parameters.AddWithValue("@campaignId", id);
            command.Parameters.AddWithValue("@firstStepId", firstStepId);
            command.Parameters.AddWithValue("@firstDelay", firstDelayMinutes);
            command.Parameters.AddWithValue("@launchedAt", launchedAt);
            command.Parameters.AddWithValue("@requestedAt", requestedAt);
            command.Parameters.AddWithValue("@launchStatus", launchStatus);
            command.Parameters.AddWithValue("@activityStatus", scheduled ? "Scheduled" : "Running");
            command.Parameters.Add("@prospectIds",SqlDbType.NVarChar,-1).Value=JsonSerializer.Serialize(eligibleProspectIds);
            command.Parameters.AddWithValue("@message", scheduled
                ? $"Campaign {name} scheduled for {startsAt:u} with {eligibleCount} prospects."
                : $"Campaign {name} launched for {eligibleCount} prospects.");
            command.Parameters.AddWithValue("@actor", tenant.UserId.ToString());
            command.Parameters.Add("@metadata", SqlDbType.NVarChar, -1).Value = metadata;
            await command.ExecuteNonQueryAsync(token);
            await transaction.CommitAsync(token);
            return new(new(id, launchStatus, eligibleCount, exclusions, launchedAt), null);
        }
        catch (SqlException exception) when (exception.Number is 2601 or 2627)
        {
            await transaction.RollbackAsync(token);
            return new(null, "One or more prospects entered another active campaign. Review the audience and try again.");
        }
    }

    private static void AddAudienceParameters(
        SqlCommand command, Guid companyId, CampaignAudienceFilters filters)
    {
        command.Parameters.AddWithValue("@companyId", companyId);
        command.Parameters.AddWithValue("@ownerUserId", (object?)filters.OwnerUserId ?? DBNull.Value);
        command.Parameters.AddWithValue("@status", (object?)filters.Status ?? DBNull.Value);
        command.Parameters.AddWithValue("@type", (object?)filters.Type ?? DBNull.Value);
        command.Parameters.Add("@types", SqlDbType.NVarChar, -1).Value = filters.Types is { Count: > 0 }
            ? JsonSerializer.Serialize(filters.Types)
            : DBNull.Value;
        command.Parameters.Add("@prospectIds", SqlDbType.NVarChar, -1).Value = filters.ProspectIds is { Count: > 0 }
            ? JsonSerializer.Serialize(filters.ProspectIds)
            : DBNull.Value;
        command.Parameters.AddWithValue("@field", filters.SearchField ?? "all");
        command.Parameters.AddWithValue("@search", string.IsNullOrWhiteSpace(filters.Search)
            ? DBNull.Value
            : filters.SearchField == "email" ? filters.Search : $"%{filters.Search}%");
        command.Parameters.AddWithValue("@createdFrom", (object?)filters.CreatedFrom?.ToDateTime(TimeOnly.MinValue) ?? DBNull.Value);
        command.Parameters.AddWithValue("@createdTo", (object?)filters.CreatedTo?.ToDateTime(TimeOnly.MinValue) ?? DBNull.Value);
        command.Parameters.AddWithValue("@updatedFrom", (object?)filters.UpdatedFrom?.ToDateTime(TimeOnly.MinValue) ?? DBNull.Value);
        command.Parameters.AddWithValue("@updatedTo", (object?)filters.UpdatedTo?.ToDateTime(TimeOnly.MinValue) ?? DBNull.Value);
    }

    private sealed record StoredAudience(
        string AudienceType,
        string? Category,
        IReadOnlyList<string>? Categories,
        CampaignAudienceFilters? Filters);
}

public sealed record CampaignLaunchResult(
    CampaignLaunchResponse? Campaign,
    string? Error,
    bool NotFound = false);
