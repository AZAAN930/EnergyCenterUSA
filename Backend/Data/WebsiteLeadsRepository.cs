using System.Data;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed partial class WebsiteLeadsRepository(SqlConnectionFactory factory)
{
    private async Task<JsonElement> Query(string sql, Guid company, CancellationToken token, params (string,object?)[] values)
    {
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@company",company);
        foreach(var (name,value) in values) command.Parameters.AddWithValue(name,value??DBNull.Value);
        var json=new StringBuilder();
        await using var reader=await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token)) if(!reader.IsDBNull(0)) json.Append(reader.GetString(0));
        using var document=JsonDocument.Parse(json.Length==0?"[]":json.ToString());
        return document.RootElement.Clone();
    }

    public async Task<bool> Enabled(Guid company,CancellationToken token)
    {
        var rows=await Query("SELECT a.enabled FROM website_leads.company_access a JOIN auth.companies c ON c.id=a.company_id WHERE a.company_id=@company AND c.status='active' AND a.enabled=1 FOR JSON PATH",company,token);
        return rows.GetArrayLength()==1;
    }

    public Task<JsonElement> AccessList(CancellationToken token)=>Query("SELECT LOWER(CONVERT(varchar(36),c.id)) id,c.name,CAST(COALESCE(a.enabled,0) AS bit) enabled FROM auth.companies c LEFT JOIN website_leads.company_access a ON a.company_id=c.id ORDER BY c.name FOR JSON PATH",Guid.Empty,token);

    public Task<JsonElement> SetAccess(Guid company,bool enabled,Guid actor,CancellationToken token)=>Query("""
        SET XACT_ABORT ON; BEGIN TRANSACTION;
        IF NOT EXISTS(SELECT 1 FROM auth.companies WHERE id=@company) THROW 51000,'Company not found.',1;
        UPDATE website_leads.company_access WITH(UPDLOCK,SERIALIZABLE) SET enabled=@enabled,updated_by=@actor,updated_at=SYSUTCDATETIME() WHERE company_id=@company;
        IF @@ROWCOUNT=0 INSERT website_leads.company_access(company_id,enabled,updated_by) VALUES(@company,@enabled,@actor);
        INSERT auth.platform_audit_logs(company_id,actor_user_id,actor,action,target,http_method,status_code,severity)
        VALUES(@company,@actor,'Control Center','website_access',CONCAT('Website Leads access: ',@enabled),'PUT',200,'info');
        COMMIT;
        SELECT @enabled enabled FOR JSON PATH;
        """,company,token,("@enabled",enabled),("@actor",actor));

    public Task<JsonElement> Setup(Guid company,CancellationToken token)=>Query("""
        SELECT JSON_QUERY((SELECT id,name,origin,mailbox_id mailboxId,enabled,CONVERT(varchar(18),version,1) version FROM website_leads.sites WHERE company_id=@company ORDER BY id FOR JSON PATH)) sites,
        JSON_QUERY((SELECT id,site_id siteId,code,title,download_url downloadUrl,subject,body,enabled,CONVERT(varchar(18),version,1) version FROM website_leads.resources WHERE company_id=@company ORDER BY id FOR JSON PATH)) resources,
        JSON_QUERY((SELECT m.id,m.email_address email,m.status,m.daily_sending_limit dailyLimit,
          (SELECT COUNT_BIG(*) FROM website_leads.email_usage u WHERE u.company_id=@company AND u.mailbox_id=m.id
           AND (u.status='sent' AND u.sent_at>=CONVERT(date,SYSUTCDATETIME()) OR u.status='processing' AND u.lease_until>=SYSUTCDATETIME())) usedToday
          FROM app_config.mailpool_mailboxes m WHERE m.company_id=@company AND m.status<>'removed' ORDER BY m.email_address FOR JSON PATH)) mailboxes
        FOR JSON PATH;
        """,company,token);

    public Task<JsonElement> SaveSite(Guid company,long id,WebsiteSiteRequest r,Guid actor,CancellationToken token)=>Query("""
        SET XACT_ABORT ON; BEGIN TRANSACTION;
        IF NOT EXISTS(SELECT 1 FROM app_config.mailpool_mailboxes WHERE company_id=@company AND id=@mailbox AND status='connected') THROW 51000,'Select a connected company account.',1;
        IF @id=0 BEGIN
          INSERT website_leads.sites(company_id,name,origin,mailbox_id,enabled,created_by) VALUES(@company,@name,@origin,@mailbox,@enabled,@actor);
          SET @id=SCOPE_IDENTITY();
        END ELSE BEGIN
          UPDATE website_leads.sites SET name=@name,origin=@origin,mailbox_id=@mailbox,enabled=@enabled,updated_at=SYSUTCDATETIME()
          WHERE company_id=@company AND id=@id AND CONVERT(varchar(18),version,1)=@version;
          IF @@ROWCOUNT=0 THROW 51001,'This website changed. Refresh and try again.',1;
        END;
        INSERT auth.platform_audit_logs(company_id,actor_user_id,actor,action,target,http_method,status_code,severity)
        VALUES(@company,@actor,'Website admin','website_setup',CONCAT('Website settings ',@id),'PUT',200,'info');
        COMMIT;
        SELECT @id id FOR JSON PATH;
        """,company,token,("@id",id),("@name",r.Name.Trim()),("@origin",r.Origin),("@mailbox",r.MailboxId),("@enabled",r.Enabled),("@actor",actor),("@version",r.Version));

    public Task<JsonElement> SaveResource(Guid company,long id,WebsiteResourceRequest r,Guid actor,CancellationToken token)=>Query("""
        SET XACT_ABORT ON; BEGIN TRANSACTION;
        IF NOT EXISTS(SELECT 1 FROM website_leads.sites WHERE company_id=@company AND id=@site) THROW 51000,'Website not found.',1;
        IF @id=0 INSERT website_leads.resources(company_id,site_id,code,title,download_url,subject,body,enabled) VALUES(@company,@site,@code,@title,@url,@subject,@body,@enabled);
        ELSE BEGIN
          UPDATE website_leads.resources SET title=@title,download_url=@url,subject=@subject,body=@body,enabled=@enabled,updated_at=SYSUTCDATETIME()
          WHERE company_id=@company AND id=@id AND site_id=@site AND code=@code AND CONVERT(varchar(18),version,1)=@version;
          IF @@ROWCOUNT=0 THROW 51001,'This resource changed. Refresh and try again.',1;
        END;
        INSERT auth.platform_audit_logs(company_id,actor_user_id,actor,action,target,http_method,status_code,severity)
        VALUES(@company,@actor,'Website admin','website_resource',CONCAT('Website resource ',@code),'PUT',200,'info');
        COMMIT;
        SELECT CAST(1 AS bit) saved FOR JSON PATH;
        """,company,token,("@id",id),("@site",r.SiteId),("@code",r.Code),("@title",r.Title.Trim()),("@url",r.DownloadUrl),("@subject",r.Subject.Trim()),("@body",r.Body),("@enabled",r.Enabled),("@version",r.Version),("@actor",actor));

    public async Task<string> RotateKey(Guid company,long site,Guid actor,CancellationToken token)
    {
        var id=Guid.NewGuid();var secret=Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        await Query("""
          SET XACT_ABORT ON; BEGIN TRANSACTION;
          IF NOT EXISTS(SELECT 1 FROM website_leads.sites WITH(UPDLOCK,HOLDLOCK) WHERE company_id=@company AND id=@site) THROW 51000,'Website not found.',1;
          UPDATE website_leads.site_keys SET revoked_at=SYSUTCDATETIME() WHERE company_id=@company AND site_id=@site AND revoked_at IS NULL;
          INSERT website_leads.site_keys(id,company_id,site_id,secret_hash,created_by) VALUES(@id,@company,@site,@hash,@actor);
          INSERT auth.platform_audit_logs(company_id,actor_user_id,actor,action,target,http_method,status_code,severity)
          VALUES(@company,@actor,'Website admin','website_key',CONCAT('Website key rotated ',@site),'POST',200,'info');
          COMMIT; SELECT CAST(1 AS bit) saved FOR JSON PATH;
          """,company,token,("@site",site),("@id",id),("@hash",SHA256.HashData(Encoding.UTF8.GetBytes(secret))),("@actor",actor));
        return $"{id:N}.{secret}";
    }

    public Task<JsonElement> Keys(Guid company,long site,CancellationToken token)=>Query("SELECT id,created_at createdAt,revoked_at revokedAt FROM website_leads.site_keys WHERE company_id=@company AND site_id=@site ORDER BY created_at DESC FOR JSON PATH",company,token,("@site",site));

    public Task<JsonElement> RevokeKey(Guid company,long site,Guid actor,CancellationToken token)=>Query("""
        SET XACT_ABORT ON; BEGIN TRANSACTION;
        UPDATE website_leads.site_keys SET revoked_at=SYSUTCDATETIME() WHERE company_id=@company AND site_id=@site AND revoked_at IS NULL;
        INSERT auth.platform_audit_logs(company_id,actor_user_id,actor,action,target,http_method,status_code,severity)
        VALUES(@company,@actor,'Website admin','website_key',CONCAT('Website key revoked ',@site),'DELETE',200,'warning');
        COMMIT; SELECT CAST(1 AS bit) saved FOR JSON PATH;
        """,company,token,("@site",site),("@actor",actor));

    public async Task<(Guid Company,long Site)?> Authenticate(string key,string origin,CancellationToken token)
    {
        var parts=key.Split('.');
        if(parts.Length!=2||!Guid.TryParseExact(parts[0],"N",out var id)||parts[1].Length!=64)return null;
        var rows=await Query("""
          SELECT s.company_id company,s.id site FROM website_leads.site_keys k
          JOIN website_leads.sites s ON s.company_id=k.company_id AND s.id=k.site_id
          JOIN website_leads.company_access a ON a.company_id=s.company_id AND a.enabled=1
          JOIN auth.companies c ON c.id=s.company_id AND c.status='active'
          WHERE k.id=@id AND k.secret_hash=@hash AND k.revoked_at IS NULL AND s.enabled=1 AND s.origin=@origin FOR JSON PATH;
          """,Guid.Empty,token,("@id",id),("@hash",SHA256.HashData(Encoding.UTF8.GetBytes(parts[1]))),("@origin",origin));
        return rows.GetArrayLength()==1?(rows[0].GetProperty("company").GetGuid(),rows[0].GetProperty("site").GetInt64()):null;
    }

    public Task<JsonElement> Intake(Guid company,long site,WebsiteIntakeRequest r,CancellationToken token)
    {
        var email=ProspectEmailNormalizer.Normalize(r.Email)!;
        var fingerprint=SHA256.HashData(Encoding.UTF8.GetBytes(email+"\n"+r.Resource));
        return Query("""
          SET XACT_ABORT ON; BEGIN TRANSACTION;
          DECLARE @now datetimeoffset=SYSUTCDATETIME(),@contact bigint,@resource bigint,@id bigint;
          IF NOT EXISTS(SELECT 1 FROM auth.companies WITH(UPDLOCK,HOLDLOCK) WHERE id=@company AND status='active') THROW 51000,'Website unavailable.',1;
          IF NOT EXISTS(SELECT 1 FROM website_leads.company_access WITH(HOLDLOCK) WHERE company_id=@company AND enabled=1) THROW 51000,'Website unavailable.',1;
          IF NOT EXISTS(SELECT 1 FROM website_leads.sites WITH(HOLDLOCK) WHERE company_id=@company AND id=@site AND enabled=1) THROW 51000,'Website unavailable.',1;
          SELECT @id=id FROM website_leads.requests WHERE company_id=@company AND site_id=@site AND request_key=@key;
          IF @id IS NOT NULL BEGIN
            IF NOT EXISTS(SELECT 1 FROM website_leads.requests WHERE id=@id AND company_id=@company AND payload_hash=@hash) THROW 51001,'Request reference already used.',1;
            COMMIT; SELECT @id id,CAST(1 AS bit) accepted FOR JSON PATH; RETURN;
          END;
          SELECT @resource=id FROM website_leads.resources WHERE company_id=@company AND site_id=@site AND code=@code AND enabled=1;
          IF @resource IS NULL THROW 51000,'Resource unavailable.',1;
          SELECT @contact=id FROM website_leads.contacts WHERE company_id=@company AND normalized_email=@email;
          IF @contact IS NULL BEGIN
            INSERT website_leads.contacts(company_id,email,normalized_email) VALUES(@company,@email,@email); SET @contact=SCOPE_IDENTITY();
          END ELSE UPDATE website_leads.contacts SET last_requested_at=@now WHERE company_id=@company AND id=@contact;
          IF (SELECT COUNT(*) FROM website_leads.requests WHERE company_id=@company AND contact_id=@contact AND created_at>DATEADD(hour,-1,@now))>=5 THROW 51002,'Please wait before requesting again.',1;
          IF (SELECT COUNT(*) FROM website_leads.requests WHERE company_id=@company AND created_at>DATEADD(minute,-1,@now))>=60 THROW 51002,'Please try again later.',1;
          SELECT TOP(1) @id=id FROM website_leads.requests WHERE company_id=@company AND site_id=@site AND contact_id=@contact AND resource_id=@resource AND created_at>DATEADD(minute,-5,@now) ORDER BY id DESC;
          IF @id IS NULL BEGIN
            INSERT website_leads.requests(company_id,site_id,resource_id,contact_id,request_key,payload_hash,email,resource_title,subject,body,download_url,mailbox_id,utm_source,utm_medium,utm_campaign)
            SELECT @company,@site,r.id,@contact,@key,@hash,@email,r.title,r.subject,r.body,r.download_url,s.mailbox_id,@source,@medium,@campaign
            FROM website_leads.resources r JOIN website_leads.sites s ON s.company_id=r.company_id AND s.id=r.site_id WHERE r.company_id=@company AND r.id=@resource;
            SET @id=SCOPE_IDENTITY();
          END;
          COMMIT; SELECT @id id,CAST(1 AS bit) accepted FOR JSON PATH;
          """,company,token,("@site",site),("@email",email),("@code",r.Resource),("@key",r.RequestId),("@hash",fingerprint),
          ("@source",r.Source?.GetValueOrDefault("utm_source")??""),("@medium",r.Source?.GetValueOrDefault("utm_medium")??""),("@campaign",r.Source?.GetValueOrDefault("utm_campaign")??""));
    }

    public Task<JsonElement> Leads(Guid company,int page,string search,string status,CancellationToken token)=>Query("""
        SELECT JSON_QUERY((SELECT id,email,resource_title resource,status,error_code errorCode,sender_email senderEmail,mailbox_id mailboxId,
          created_at createdAt,sent_at sentAt,utm_source source,CONVERT(varchar(18),version,1) version
          FROM website_leads.requests WHERE company_id=@company AND email LIKE @search AND (@status='' OR status=@status)
          ORDER BY created_at DESC,id DESC OFFSET @offset ROWS FETCH NEXT 30 ROWS ONLY FOR JSON PATH)) items,
          (SELECT COUNT_BIG(*) FROM website_leads.requests WHERE company_id=@company AND email LIKE @search AND (@status='' OR status=@status)) total FOR JSON PATH;
        """,company,token,("@offset",(page-1)*30),("@search","%"+search.Replace("[","[[]").Replace("%","[%]").Replace("_","[_]")+"%"),("@status",status));

    public Task<JsonElement> Attempts(Guid company,long id,CancellationToken token)=>Query("SELECT attempt_number number,mailbox_id mailboxId,result,error_code errorCode,started_at startedAt,completed_at completedAt FROM website_leads.delivery_attempts WHERE company_id=@company AND request_id=@id ORDER BY attempt_number FOR JSON PATH",company,token,("@id",id));

    public Task<JsonElement> Retry(Guid company,long id,WebsiteRetryRequest r,Guid actor,CancellationToken token)=>Query("""
        SET XACT_ABORT ON; BEGIN TRANSACTION;
        IF NOT EXISTS(SELECT 1 FROM app_config.mailpool_mailboxes WHERE company_id=@company AND id=@mailbox AND status='connected') THROW 51000,'Select a connected company account.',1;
        UPDATE website_leads.requests SET mailbox_id=@mailbox,status='queued',next_attempt_at=SYSUTCDATETIME(),error_code=NULL,updated_at=SYSUTCDATETIME()
        WHERE company_id=@company AND id=@id AND status IN('account_limit','failed') AND attempt_count<5 AND CONVERT(varchar(18),version,1)=@version;
        IF @@ROWCOUNT=0 THROW 51001,'Request changed or cannot be retried. Refresh the list.',1;
        INSERT auth.platform_audit_logs(company_id,actor_user_id,actor,action,target,http_method,status_code,severity)
        VALUES(@company,@actor,'Website admin','website_retry',CONCAT('Website request retry ',@id),'POST',200,'info');
        COMMIT; SELECT CAST(1 AS bit) queued FOR JSON PATH;
        """,company,token,("@id",id),("@mailbox",r.MailboxId),("@version",r.Version),("@actor",actor));

    public Task<JsonElement> Resolve(Guid company,long id,WebsiteResolveRequest r,Guid actor,CancellationToken token)=>Query("""
        SET XACT_ABORT ON; BEGIN TRANSACTION;
        UPDATE website_leads.requests SET status=CASE WHEN @delivered=1 THEN 'sent' ELSE 'cancelled' END,
        sent_at=CASE WHEN @delivered=1 THEN send_started_at ELSE NULL END,error_code='reviewed_by_admin',updated_at=SYSUTCDATETIME()
        WHERE company_id=@company AND id=@id AND status='needs_review' AND CONVERT(varchar(18),version,1)=@version;
        IF @@ROWCOUNT=0 THROW 51001,'Request changed or is not awaiting review. Refresh the list.',1;
        INSERT auth.platform_audit_logs(company_id,actor_user_id,actor,action,target,http_method,status_code,severity)
        VALUES(@company,@actor,'Website admin','website_review',CONCAT('Website delivery reviewed ',@id,', delivered: ',@delivered),'POST',200,'warning');
        COMMIT; SELECT CAST(1 AS bit) saved FOR JSON PATH;
        """,company,token,("@id",id),("@delivered",r.Delivered),("@version",r.Version),("@actor",actor));
}
