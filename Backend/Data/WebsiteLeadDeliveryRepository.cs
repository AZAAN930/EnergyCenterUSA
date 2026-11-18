using System.Text.Json;
using Backend.Contracts;

namespace Backend.Data;

public sealed partial class WebsiteLeadsRepository
{
    public async Task<WebsiteDelivery?> Claim(CancellationToken token)
    {
        var rows=await Query("""
          SET XACT_ABORT ON; BEGIN TRANSACTION;
          DECLARE @id bigint,@owner uniqueidentifier,@mailbox uniqueidentifier,@lease uniqueidentifier=NEWID(),@now datetimeoffset=SYSUTCDATETIME();
          SELECT TOP(1) @id=r.id,@owner=r.company_id FROM website_leads.requests r
          JOIN website_leads.company_access a ON a.company_id=r.company_id AND a.enabled=1
          JOIN auth.companies c ON c.id=r.company_id AND c.status='active'
          JOIN website_leads.sites s ON s.company_id=r.company_id AND s.id=r.site_id AND s.enabled=1
          WHERE (r.status='queued' AND r.next_attempt_at<=@now OR r.status='sending' AND r.lease_until<@now)
          ORDER BY r.next_attempt_at,r.id;
          IF @id IS NULL BEGIN COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN; END;
          DECLARE @companyLimit int,@mailboxLimit int;
          SELECT @companyLimit=daily_email_limit FROM auth.companies WITH(UPDLOCK,HOLDLOCK) WHERE id=@owner AND status='active';
          SELECT @mailbox=mailbox_id FROM website_leads.requests WITH(UPDLOCK,HOLDLOCK) WHERE company_id=@owner AND id=@id AND (status='queued' OR status='sending' AND lease_until<@now);
          IF @mailbox IS NULL BEGIN COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN; END;
          IF EXISTS(SELECT 1 FROM website_leads.requests WHERE id=@id AND status='sending') BEGIN
            UPDATE website_leads.requests SET status='needs_review',error_code='delivery_uncertain',lease_token=NULL,lease_until=NULL,updated_at=@now WHERE id=@id AND company_id=@owner;
            UPDATE website_leads.delivery_attempts SET result='needs_review',error_code='delivery_uncertain',completed_at=@now WHERE company_id=@owner AND request_id=@id AND completed_at IS NULL;
            COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN;
          END;
          SELECT @mailboxLimit=daily_sending_limit FROM app_config.mailpool_mailboxes WITH(UPDLOCK,HOLDLOCK) WHERE company_id=@owner AND id=@mailbox AND status='connected';
          IF @companyLimit IS NULL OR NOT EXISTS(SELECT 1 FROM website_leads.company_access WITH(HOLDLOCK) WHERE company_id=@owner AND enabled=1)
          BEGIN COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN; END;
          IF @mailboxLimit IS NULL BEGIN
            UPDATE website_leads.requests SET status='failed',error_code='account_disconnected',updated_at=@now WHERE company_id=@owner AND id=@id;
            COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN;
          END;
          IF NOT EXISTS(SELECT 1 FROM website_leads.requests r JOIN website_leads.resources f ON f.company_id=r.company_id AND f.site_id=r.site_id AND f.id=r.resource_id AND f.enabled=1 JOIN website_leads.sites s ON s.company_id=r.company_id AND s.id=r.site_id AND s.enabled=1 WHERE r.company_id=@owner AND r.id=@id) BEGIN
            UPDATE website_leads.requests SET status='cancelled',error_code='resource_disabled',updated_at=@now WHERE company_id=@owner AND id=@id;
            COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN;
          END;
          IF EXISTS(SELECT 1 FROM website_leads.requests r WHERE r.company_id=@owner AND r.id=@id AND (
            EXISTS(SELECT 1 FROM lead_management.unsubscribe_emails u WHERE u.company_id=@owner AND LOWER(LTRIM(RTRIM(u.email)))=r.email AND u.resubscribed_at IS NULL)
            OR EXISTS(SELECT 1 FROM lead_management.prospects p WHERE p.company_id=@owner AND p.normalized_email=r.email COLLATE Latin1_General_100_CI_AS AND p.email_opted_out=1))) BEGIN
            UPDATE website_leads.requests SET status='blocked',error_code='recipient_restricted',updated_at=@now WHERE company_id=@owner AND id=@id;
            COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN;
          END;
          IF @companyLimit<=(SELECT COUNT_BIG(*) FROM website_leads.email_usage WHERE company_id=@owner AND (status='sent' AND sent_at>=CONVERT(date,@now) OR status='processing' AND lease_until>=@now))
          OR @mailboxLimit<=(SELECT COUNT_BIG(*) FROM website_leads.email_usage WHERE company_id=@owner AND mailbox_id=@mailbox AND (status='sent' AND sent_at>=CONVERT(date,@now) OR status='processing' AND lease_until>=@now)) BEGIN
            UPDATE website_leads.requests SET status='account_limit',error_code='daily_limit',updated_at=@now WHERE company_id=@owner AND id=@id;
            COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN;
          END;
          UPDATE website_leads.requests SET status='sending',lease_token=@lease,lease_until=DATEADD(minute,15,@now),send_started_at=@now,attempt_count=attempt_count+1,sender_email=(SELECT email_address FROM app_config.mailpool_mailboxes WHERE company_id=@owner AND id=@mailbox),updated_at=@now
          WHERE company_id=@owner AND id=@id AND status='queued' AND attempt_count<5;
          IF @@ROWCOUNT=0 BEGIN COMMIT; SELECT 1 empty WHERE 1=0 FOR JSON PATH; RETURN; END;
          INSERT website_leads.delivery_attempts(company_id,request_id,attempt_number,mailbox_id,lease_token)
          SELECT company_id,id,attempt_count,mailbox_id,@lease FROM website_leads.requests WHERE company_id=@owner AND id=@id;
          COMMIT;
          SELECT id,company_id companyId,mailbox_id mailboxId,lease_token lease,attempt_count attempt,email,subject,body,download_url downloadUrl FROM website_leads.requests WHERE company_id=@owner AND id=@id AND lease_token=@lease FOR JSON PATH;
          """,Guid.Empty,token);
        return rows.GetArrayLength()==0?null:rows[0].Deserialize<WebsiteDelivery>(new JsonSerializerOptions{PropertyNameCaseInsensitive=true});
    }

    public Task<JsonElement> Complete(WebsiteDelivery d,string status,string? code,string? provider,CancellationToken token)=>Query("""
        SET XACT_ABORT ON; BEGIN TRANSACTION;
        UPDATE website_leads.requests SET status=@status,error_code=@code,provider_message_id=@provider,
        sent_at=CASE WHEN @status='sent' THEN SYSUTCDATETIME() ELSE sent_at END,
        next_attempt_at=DATEADD(minute,5,SYSUTCDATETIME()),lease_token=NULL,lease_until=NULL,updated_at=SYSUTCDATETIME()
        WHERE company_id=@company AND id=@id AND lease_token=@lease AND status='sending';
        IF @@ROWCOUNT=1 UPDATE website_leads.delivery_attempts SET result=@status,error_code=@code,provider_message_id=@provider,completed_at=SYSUTCDATETIME()
        WHERE company_id=@company AND request_id=@id AND lease_token=@lease AND completed_at IS NULL;
        COMMIT; SELECT CAST(1 AS bit) saved FOR JSON PATH;
        """,d.CompanyId,token,("@id",d.Id),("@lease",d.Lease),("@status",status),("@code",code),("@provider",provider));
}
