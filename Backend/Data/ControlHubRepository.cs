using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class ControlHubRepository(SqlConnectionFactory factory,Backend.Services.MailboxCredentialProtector credentialProtector,Backend.Services.MailpoolHealthClient mailpoolHealth)
{
  public async Task<ControlHubDashboardResponse> DashboardAsync(CancellationToken token)
  {
    const string sql="""
      SELECT c.id,c.name,c.slug,c.status,c.plan_code,
        (SELECT COUNT(*) FROM auth.company_memberships x WHERE x.company_id=c.id AND x.status='active'),
        (SELECT COUNT(*) FROM app_config.mailpool_mailboxes x WHERE x.company_id=c.id AND x.status='connected'),
        (SELECT COUNT(*) FROM lead_management.campaign_messages x WHERE x.company_id=c.id AND x.status='sent' AND x.sent_at>=CONVERT(date,SYSUTCDATETIME())),
        c.daily_email_limit,
        (SELECT COUNT(*) FROM lead_management.prospects x WHERE x.company_id=c.id AND x.created_at>=CONVERT(date,SYSUTCDATETIME())),
        c.daily_lead_limit,c.dashboard_theme
      FROM auth.companies c ORDER BY c.name;
      SELECT u.id,c.id,u.username,u.full_name,u.email,c.name,cm.role,cm.status,u.must_change_password,u.daily_prospect_limit,u.last_login_at,
        COALESCE((SELECT STRING_AGG(um.module_code,',') FROM auth.user_modules um WHERE um.user_id=u.id),'')
      FROM auth.company_memberships cm JOIN auth.users u ON u.id=cm.user_id JOIN auth.companies c ON c.id=cm.company_id
      WHERE NOT EXISTS(SELECT 1 FROM auth.user_roles ur JOIN auth.roles r ON r.id=ur.role_id WHERE ur.user_id=u.id AND r.code='super_admin')
      ORDER BY c.name,u.full_name;
      SELECT m.id,c.id,m.email_address,c.name,m.provider,m.status,
        (SELECT COUNT(*) FROM lead_management.campaign_messages msg
         JOIN lead_management.campaign_enrollments enrollment
           ON enrollment.company_id=msg.company_id AND enrollment.campaign_id=msg.campaign_id AND enrollment.id=msg.enrollment_id
         WHERE enrollment.mailbox_id=m.id AND msg.status='sent' AND msg.sent_at>=CONVERT(date,SYSUTCDATETIME())),
        m.daily_sending_limit,m.tested_at,m.sender_name,m.imap_host,m.imap_port,m.imap_security,
        m.imap_username,m.smtp_host,m.smtp_port,m.smtp_security,m.use_imap_credentials,m.smtp_username,
        (SELECT COUNT(DISTINCT enrollment.campaign_id)
         FROM lead_management.campaign_enrollments enrollment
         JOIN lead_management.campaigns campaign ON campaign.company_id=enrollment.company_id AND campaign.id=enrollment.campaign_id
         WHERE enrollment.company_id=m.company_id AND enrollment.mailbox_id=m.id
           AND enrollment.status='active' AND campaign.status IN('running','paused')),
        (SELECT COUNT(*) FROM lead_management.campaign_enrollments enrollment
         JOIN lead_management.campaigns campaign ON campaign.company_id=enrollment.company_id AND campaign.id=enrollment.campaign_id
         WHERE enrollment.company_id=m.company_id AND enrollment.mailbox_id=m.id
           AND enrollment.status='active' AND campaign.status IN('running','paused'))
      FROM app_config.mailpool_mailboxes m JOIN auth.companies c ON c.id=m.company_id
      WHERE m.status<>'removed' ORDER BY c.name,m.email_address;
      SELECT campaign.id,company.id,company.name,campaign.name,campaign.status,
        (SELECT COUNT_BIG(*) FROM lead_management.campaign_messages message
         WHERE message.company_id=campaign.company_id AND message.campaign_id=campaign.id
           AND message.status='sent' AND message.sent_at>=CONVERT(date,SYSUTCDATETIME())),
        campaign.daily_send_limit,
        (SELECT COUNT_BIG(*) FROM lead_management.campaign_messages message
         WHERE message.company_id=campaign.company_id
           AND message.status='sent' AND message.sent_at>=CONVERT(date,SYSUTCDATETIME())),
        company.daily_email_limit,mailbox.id,mailbox.email_address,mailbox.status,selected.is_active,
        (SELECT COUNT_BIG(*) FROM lead_management.campaign_messages message
         JOIN lead_management.campaign_enrollments enrollment
           ON enrollment.company_id=message.company_id AND enrollment.campaign_id=message.campaign_id AND enrollment.id=message.enrollment_id
         WHERE message.company_id=campaign.company_id AND enrollment.mailbox_id=mailbox.id
           AND message.status='sent' AND message.sent_at>=CONVERT(date,SYSUTCDATETIME())),
        mailbox.daily_sending_limit,
        (SELECT COUNT_BIG(*) FROM lead_management.campaign_messages message
         JOIN lead_management.campaign_enrollments enrollment
           ON enrollment.company_id=message.company_id AND enrollment.campaign_id=message.campaign_id AND enrollment.id=message.enrollment_id
         WHERE message.company_id=campaign.company_id AND message.campaign_id=campaign.id
           AND enrollment.mailbox_id=mailbox.id AND message.status='sent'
           AND message.sent_at>=CONVERT(date,SYSUTCDATETIME())),
        (SELECT COUNT_BIG(*) FROM lead_management.campaign_enrollments enrollment
         WHERE enrollment.company_id=campaign.company_id AND enrollment.campaign_id=campaign.id
           AND enrollment.mailbox_id=mailbox.id AND enrollment.status='active'),
        (SELECT COUNT_BIG(*) FROM lead_management.campaign_enrollments enrollment
         WHERE enrollment.company_id=campaign.company_id AND enrollment.campaign_id=campaign.id
           AND enrollment.mailbox_id=mailbox.id AND enrollment.status='active' AND mailbox.status<>'connected')
      FROM lead_management.campaigns campaign
      JOIN auth.companies company ON company.id=campaign.company_id
      JOIN lead_management.campaign_mailboxes selected
        ON selected.company_id=campaign.company_id AND selected.campaign_id=campaign.id
      JOIN app_config.mailpool_mailboxes mailbox
        ON mailbox.company_id=selected.company_id AND mailbox.id=selected.mailbox_id
      WHERE campaign.status IN('scheduled','running','paused')
        AND (selected.is_active=1 OR EXISTS(
          SELECT 1 FROM lead_management.campaign_enrollments enrollment
          WHERE enrollment.company_id=selected.company_id AND enrollment.campaign_id=selected.campaign_id
            AND enrollment.mailbox_id=selected.mailbox_id AND enrollment.status='active'))
      ORDER BY company.name,campaign.name,selected.is_active DESC,selected.selection_order;
      SELECT TOP(1) CONVERT(varchar(10),s.id),N'Platform default',s.discovery_provider,s.intent_provider,COALESCE(s.primary_model,N''),
        CONVERT(bit,CASE WHEN NULLIF(s.google_places_api_key,N'') IS NULL THEN 0 ELSE 1 END),
        CONVERT(bit,CASE WHEN NULLIF(s.primary_api_key,N'') IS NULL THEN 0 ELSE 1 END),s.updated_at
      FROM app_config.scraper_configuration s;
      SELECT TOP(1000) ROW_NUMBER() OVER(ORDER BY events.created_at DESC,events.source_id DESC),events.created_at,events.agency,events.actor,events.module,events.action,events.target,events.severity
      FROM (
        SELECT a.id source_id,a.created_at,c.name agency,a.actor,
          CASE WHEN a.event_type LIKE 'campaign_%' OR a.source LIKE '%Campaign%' THEN 'Campaigns'
               WHEN a.event_type LIKE '%email%' OR a.event_type IN('message_sent','message_failed','open','click','reply') THEN 'Email Delivery'
               WHEN a.event_type LIKE 'prospect_%' OR a.source LIKE '%Prospect%' THEN 'Prospects'
               ELSE COALESCE(NULLIF(a.source,''),'Workspace') END module,
          a.event_type action,a.message target,
          CASE WHEN a.event_type LIKE '%fail%' OR a.event_type LIKE '%error%' THEN 'critical' ELSE 'info' END severity
        FROM lead_management.activity_logs a JOIN auth.companies c ON c.id=a.company_id
        UNION ALL
        SELECT audit.id,audit.created_at,c.name,audit.actor,
          CASE WHEN audit.target LIKE 'Mailbox%' THEN 'Mailboxes'
               WHEN audit.target LIKE 'Campaign%' THEN 'Campaigns'
               WHEN audit.target LIKE 'Prospect%' THEN 'Prospects'
               WHEN audit.target LIKE 'User%' OR audit.target LIKE 'Company%' THEN 'Administration'
               WHEN audit.target LIKE 'Background%' OR audit.target LIKE 'Workspace setting%' THEN 'Settings'
               WHEN audit.target LIKE 'AI assistant%' THEN 'Prospect Finder'
               ELSE 'Workspace' END,
          audit.action,audit.target,audit.severity
        FROM auth.platform_audit_logs audit JOIN auth.companies c ON c.id=audit.company_id
        WHERE audit.http_method<>'GET' OR audit.status_code>=400
        UNION ALL
        SELECT -CONVERT(bigint,CHECKSUM(job.id)),job.created_at,c.name,COALESCE(u.username,'System'),'Prospect Finder',
          CASE WHEN job.status IN('completed','partially_completed') THEN 'Scraper job completed'
               WHEN job.status IN('failed','cancelled') THEN 'Scraper job failed'
               ELSE 'Scraper job started' END,
          CONCAT('Requested ',job.requested_total,' leads; delivered ',job.delivered_count,'; status ',job.status),
          CASE WHEN job.status='failed' THEN 'critical' WHEN job.status='cancelled' THEN 'warning' ELSE 'info' END
        FROM lead_scraper.jobs job JOIN auth.companies c ON c.id=job.company_id LEFT JOIN auth.users u ON u.id=job.owner_user_id
      ) events ORDER BY events.created_at DESC,events.source_id DESC;
      """;
    await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c); await using var r=await cmd.ExecuteReaderAsync(token);
    var agencies=new List<ControlHubAgencyResponse>(); while(await r.ReadAsync(token)){var status=r.GetString(3);agencies.Add(new(r.GetGuid(0),r.GetString(1),r.GetString(2),status,Title(r.GetString(4)),r.GetInt32(5),r.GetInt32(6),r.GetInt32(7),r.GetInt32(8),r.GetInt32(9),r.GetInt32(10),status=="active"?"healthy":"critical",Title(r.GetString(11))));}
    await r.NextResultAsync(token); var users=new List<ControlHubUserResponse>(); while(await r.ReadAsync(token))users.Add(new(r.GetGuid(0),r.GetGuid(1),r.GetString(2),r.GetString(3),r.GetString(4),r.GetString(5),r.GetString(6)=="company_admin"?"Admin":"User",Title(r.GetString(7)),r.GetBoolean(8),r.IsDBNull(9)?null:r.GetInt32(9),r.IsDBNull(10)?null:r.GetFieldValue<DateTimeOffset>(10),r.GetString(11).Split(',',StringSplitOptions.RemoveEmptyEntries)));
    await r.NextResultAsync(token); var mailboxes=new List<ControlHubMailboxResponse>(); while(await r.ReadAsync(token)){var status=r.GetString(5);mailboxes.Add(new(r.GetGuid(0),r.GetGuid(1),r.GetString(2),r.GetString(3),Title(r.GetString(4)),status=="connected"?"healthy":status=="error"?"critical":"warning",status,r.GetInt32(6),r.GetInt32(7),r.IsDBNull(8)?null:r.GetFieldValue<DateTimeOffset>(8),SenderName:r.GetString(9),ImapHost:r.GetString(10),ImapPort:r.GetInt32(11),ImapSecurity:r.GetString(12),ImapUsername:r.GetString(13),SmtpHost:r.GetString(14),SmtpPort:r.GetInt32(15),SmtpSecurity:r.GetString(16),UseImapCredentials:r.GetBoolean(17),SmtpUsername:r.IsDBNull(18)?null:r.GetString(18),AffectedCampaigns:r.GetInt32(19),AffectedProspects:r.GetInt32(20)));}
    await r.NextResultAsync(token); var capacityRows=new List<CampaignCapacityRow>(); while(await r.ReadAsync(token))capacityRows.Add(new(r.GetInt64(0),r.GetGuid(1),r.GetString(2),r.GetString(3),r.GetString(4),r.GetInt64(5),r.GetInt32(6),r.GetInt64(7),r.GetInt32(8),r.GetGuid(9),r.GetString(10),r.GetString(11),r.GetBoolean(12),r.GetInt64(13),r.GetInt32(14),r.GetInt64(15),r.GetInt64(16),r.GetInt64(17)));
    var capacity=capacityRows.GroupBy(row=>row.CampaignId).Select(group=>{var first=group.First();var boxes=group.Select(row=>new ControlHubCampaignMailboxCapacityResponse(row.MailboxId,row.MailboxEmail,row.MailboxStatus,row.Selected,row.MailboxSentToday,row.MailboxLimit,row.CampaignMailboxSentToday,row.AssignedProspects,row.WaitingProspects)).ToArray();return new ControlHubCampaignCapacityResponse(first.CampaignId,first.CompanyId,first.Agency,first.Campaign,first.Status,first.CampaignSentToday,first.CampaignLimit,first.CompanySentToday,first.CompanyLimit,boxes.Sum(box=>box.WaitingProspects),boxes);}).ToArray();
    await r.NextResultAsync(token); var providers=new List<ControlHubProviderResponse>(); while(await r.ReadAsync(token)){var google=r.GetBoolean(5);var ai=r.GetBoolean(6);providers.Add(new(r.GetString(0),r.GetString(1),Title(r.GetString(2)),Title(r.GetString(3)),r.GetString(4),google,ai,r.GetFieldValue<DateTimeOffset>(7),google&&ai?"healthy":"warning"));}
    await r.NextResultAsync(token); var activity=new List<ControlHubActivityResponse>(); while(await r.ReadAsync(token))activity.Add(new(r.GetInt64(0),r.GetFieldValue<DateTimeOffset>(1),r.GetString(2),r.GetString(3),Title(r.GetString(4)),Title(r.GetString(5)),r.GetString(6),r.GetString(7)));
    return await mailpoolHealth.EnrichAsync(new(agencies,users,mailboxes,providers,activity,[],capacity),token);
  }

  public async Task CreateCompanyAsync(CreateControlHubCompanyRequest request,Guid actor,CancellationToken token)
  { const string sql="INSERT auth.companies(name,slug,status,created_by,plan_code,daily_email_limit,daily_lead_limit) VALUES(@name,@slug,'active',@actor,@plan,@email,@lead)"; await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@name",request.Name);cmd.Parameters.AddWithValue("@slug",request.Slug!);cmd.Parameters.AddWithValue("@actor",actor);cmd.Parameters.AddWithValue("@plan",request.Plan.ToLowerInvariant());cmd.Parameters.AddWithValue("@email",request.EmailLimit);cmd.Parameters.AddWithValue("@lead",request.LeadLimit);await cmd.ExecuteNonQueryAsync(token); }
  public async Task<bool> UpdateCompanyAsync(Guid id,UpdateControlHubCompanyRequest request,CancellationToken token)
  { const string sql="UPDATE auth.companies SET name=@name,slug=@slug,status=@status,plan_code=@plan,daily_email_limit=@email,daily_lead_limit=@lead,updated_at=SYSUTCDATETIME() WHERE id=@id";await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@id",id);cmd.Parameters.AddWithValue("@name",request.Name);cmd.Parameters.AddWithValue("@slug",request.Slug);cmd.Parameters.AddWithValue("@status",request.Status);cmd.Parameters.AddWithValue("@plan",request.Plan.ToLowerInvariant());cmd.Parameters.AddWithValue("@email",request.EmailLimit);cmd.Parameters.AddWithValue("@lead",request.LeadLimit);return await cmd.ExecuteNonQueryAsync(token)==1;}
  public async Task<bool> ArchiveCompanyAsync(Guid id,CancellationToken token)
  {await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("UPDATE auth.companies SET status='deactivated',updated_at=SYSUTCDATETIME() WHERE id=@id",c);cmd.Parameters.AddWithValue("@id",id);return await cmd.ExecuteNonQueryAsync(token)==1;}

  public async Task CreateUserAsync(CreateControlHubUserRequest request,string password,Guid actor,CancellationToken token)
  {await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var tx=(SqlTransaction)await c.BeginTransactionAsync(token);var id=Guid.NewGuid();var admin=request.Role.Equals("Admin",StringComparison.OrdinalIgnoreCase);await using(var cmd=new SqlCommand("INSERT auth.users(id,email,username,full_name,password_hash,is_active,must_change_password,daily_prospect_limit) VALUES(@id,@email,@username,@name,@hash,1,1,@limit); INSERT auth.company_memberships(company_id,user_id,role,status,created_by) VALUES(@company,@id,@membership,'active',@actor); INSERT auth.user_roles(user_id,role_id,assigned_by) SELECT @id,id,@actor FROM auth.roles WHERE code=@role; INSERT auth.user_modules(user_id,module_code,assigned_by) SELECT @id,code,@actor FROM auth.modules WHERE code IN(SELECT value FROM STRING_SPLIT(@modules,','));",c,tx)){cmd.Parameters.AddWithValue("@id",id);cmd.Parameters.AddWithValue("@email",request.Email.Trim().ToLowerInvariant());cmd.Parameters.AddWithValue("@username",request.Username.Trim());cmd.Parameters.AddWithValue("@name",request.FullName.Trim());cmd.Parameters.AddWithValue("@hash",BCrypt.Net.BCrypt.HashPassword(password,12));cmd.Parameters.AddWithValue("@limit",(object?)request.DailyLeadLimit??DBNull.Value);cmd.Parameters.AddWithValue("@company",request.CompanyId);cmd.Parameters.AddWithValue("@membership",admin?"company_admin":"manager");cmd.Parameters.AddWithValue("@role",admin?"admin":"manager");cmd.Parameters.AddWithValue("@modules",string.Join(',',request.Modules));cmd.Parameters.AddWithValue("@actor",actor);await cmd.ExecuteNonQueryAsync(token);}await tx.CommitAsync(token);}
  public async Task<bool> UpdateUserAsync(Guid id,UpdateControlHubUserRequest request,CancellationToken token)
  {var admin=request.Role.Equals("Admin",StringComparison.OrdinalIgnoreCase);const string sql="UPDATE u SET is_active=@active,daily_prospect_limit=@limit,updated_at=SYSUTCDATETIME() FROM auth.users u JOIN auth.company_memberships cm ON cm.user_id=u.id AND cm.company_id=@company WHERE u.id=@id; IF @@ROWCOUNT=0 RETURN; UPDATE auth.company_memberships SET role=@role,status=CASE WHEN @active=1 THEN 'active' ELSE 'suspended' END,updated_at=SYSUTCDATETIME() WHERE company_id=@company AND user_id=@id; DELETE FROM auth.user_roles WHERE user_id=@id; INSERT auth.user_roles(user_id,role_id) SELECT @id,id FROM auth.roles WHERE code=@roleCode; DELETE FROM auth.user_modules WHERE user_id=@id; INSERT auth.user_modules(user_id,module_code) SELECT @id,code FROM auth.modules WHERE code IN(SELECT value FROM STRING_SPLIT(@modules,','));";await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@id",id);cmd.Parameters.AddWithValue("@company",request.CompanyId);cmd.Parameters.AddWithValue("@active",request.IsActive);cmd.Parameters.AddWithValue("@limit",(object?)request.DailyLeadLimit??DBNull.Value);cmd.Parameters.AddWithValue("@role",admin?"company_admin":"manager");cmd.Parameters.AddWithValue("@roleCode",admin?"admin":"manager");cmd.Parameters.AddWithValue("@modules",string.Join(',',request.Modules));return await cmd.ExecuteNonQueryAsync(token)>0;}
  public async Task<bool> ArchiveUserAsync(Guid id,Guid companyId,CancellationToken token){await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("UPDATE auth.company_memberships SET status='suspended',updated_at=SYSUTCDATETIME() WHERE company_id=@company AND user_id=@id; IF NOT EXISTS(SELECT 1 FROM auth.company_memberships WHERE user_id=@id AND status='active') UPDATE auth.users SET is_active=0,updated_at=SYSUTCDATETIME() WHERE id=@id;",c);cmd.Parameters.AddWithValue("@id",id);cmd.Parameters.AddWithValue("@company",companyId);return await cmd.ExecuteNonQueryAsync(token)>0;}
  public async Task<bool> ResetUserPasswordAsync(Guid id,string password,CancellationToken token){await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("UPDATE auth.users SET password_hash=@hash,must_change_password=1,failed_login_attempts=0,locked_until=NULL,updated_at=SYSUTCDATETIME() WHERE id=@id",c);cmd.Parameters.AddWithValue("@id",id);cmd.Parameters.AddWithValue("@hash",BCrypt.Net.BCrypt.HashPassword(password,12));return await cmd.ExecuteNonQueryAsync(token)==1;}
  public Task<bool> UpdateMailboxAsync(Guid id,UpdateControlHubMailboxRequest request,CancellationToken token)=>SetMailboxStateAsync(id,request.DailySendingLimit,request.Status,token);
  public async Task CreateMailboxAsync(CreateControlHubMailboxRequest request,Guid actor,CancellationToken token)
  {const string sql="""
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;
    DECLARE @existingId uniqueidentifier,@existingCompany uniqueidentifier,@blockingCampaigns nvarchar(1500);
    SELECT @existingId=id,@existingCompany=company_id
    FROM app_config.mailpool_mailboxes WITH(UPDLOCK,HOLDLOCK)
    WHERE email_address=@email AND status<>'removed';
    SELECT @blockingCampaigns=STRING_AGG(CONVERT(nvarchar(max),campaign.name),N', ')
    FROM lead_management.campaigns campaign
    JOIN app_config.mailpool_mailboxes historical
      ON historical.company_id=campaign.company_id AND historical.email_address=@email
    WHERE historical.company_id<>@company
      AND campaign.status IN('scheduled','running','paused')
      AND (campaign.mailbox_id=historical.id OR EXISTS(
        SELECT 1 FROM lead_management.campaign_mailboxes selected
        WHERE selected.company_id=campaign.company_id AND selected.campaign_id=campaign.id
          AND selected.mailbox_id=historical.id AND selected.is_active=1));
    IF @blockingCampaigns IS NOT NULL
    BEGIN
      DECLARE @blockedMessage nvarchar(2048)=CONCAT(N'This mailbox cannot be moved while these campaigns are active: ',LEFT(@blockingCampaigns,1800),N'. Pause is still active; stop or complete them before moving the mailbox.');
      THROW 51014,@blockedMessage,1;
    END;
    IF NOT EXISTS(SELECT 1 FROM auth.companies WHERE id=@company AND status='active')
      THROW 51004,'Active company was not found.',1;
    IF @existingId IS NULL OR @existingCompany<>@company
    BEGIN
      IF @existingId IS NOT NULL
        UPDATE app_config.mailpool_mailboxes
        SET status='removed',imap_password_encrypted=N'',use_imap_credentials=1,
            smtp_username=NULL,smtp_password_encrypted=NULL,updated_at=SYSUTCDATETIME()
        WHERE id=@existingId;
      INSERT app_config.mailpool_mailboxes(id,company_id,provider,email_address,sender_name,
        imap_host,imap_port,imap_security,imap_username,imap_password_encrypted,
        smtp_host,smtp_port,smtp_security,use_imap_credentials,smtp_username,smtp_password_encrypted,
        status,tested_at,created_by,daily_sending_limit)
      VALUES(@id,@company,'mailpool',@email,@sender,@imapHost,@imapPort,@imapSecurity,@imapUser,@imapPassword,
        @smtpHost,@smtpPort,@smtpSecurity,@shared,@smtpUser,@smtpPassword,'connected',SYSUTCDATETIME(),@actor,@limit);
    END
    ELSE
    BEGIN
      UPDATE app_config.mailpool_mailboxes
      SET sender_name=@sender,imap_host=@imapHost,imap_port=@imapPort,imap_security=@imapSecurity,
        imap_username=@imapUser,imap_password_encrypted=@imapPassword,smtp_host=@smtpHost,
        smtp_port=@smtpPort,smtp_security=@smtpSecurity,use_imap_credentials=@shared,
        smtp_username=@smtpUser,smtp_password_encrypted=@smtpPassword,status='connected',
        daily_sending_limit=@limit,tested_at=SYSUTCDATETIME(),updated_at=SYSUTCDATETIME()
      WHERE id=@existingId;
    END;
    UPDATE message
    SET error_message=NULL,updated_at=SYSUTCDATETIME()
    FROM lead_management.campaign_messages message
    JOIN lead_management.campaign_enrollments enrollment
      ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
    WHERE message.company_id=@company AND enrollment.mailbox_id=COALESCE(@existingId,@id)
      AND message.status='pending'
      AND message.error_message='Sending mailbox credentials could not be decrypted. Reconnect the mailbox before resuming.';
    COMMIT TRANSACTION;
    """;var shared=request.UseImapCredentials;await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@id",Guid.NewGuid());cmd.Parameters.AddWithValue("@company",request.CompanyId);cmd.Parameters.AddWithValue("@email",request.EmailAddress.Trim().ToLowerInvariant());cmd.Parameters.AddWithValue("@sender",request.SenderName.Trim());cmd.Parameters.AddWithValue("@imapHost",request.ImapHost.Trim().ToLowerInvariant());cmd.Parameters.AddWithValue("@imapPort",request.ImapPort);cmd.Parameters.AddWithValue("@imapSecurity",request.ImapSecurity);cmd.Parameters.AddWithValue("@imapUser",request.ImapUsername.Trim());cmd.Parameters.AddWithValue("@imapPassword",credentialProtector.Protect(request.ImapPassword));cmd.Parameters.AddWithValue("@smtpHost",request.SmtpHost.Trim().ToLowerInvariant());cmd.Parameters.AddWithValue("@smtpPort",request.SmtpPort);cmd.Parameters.AddWithValue("@smtpSecurity",request.SmtpSecurity);cmd.Parameters.AddWithValue("@shared",shared);cmd.Parameters.AddWithValue("@smtpUser",shared?DBNull.Value:(object)request.SmtpUsername!.Trim());cmd.Parameters.AddWithValue("@smtpPassword",shared?DBNull.Value:(object)credentialProtector.Protect(request.SmtpPassword!));cmd.Parameters.AddWithValue("@actor",actor);cmd.Parameters.AddWithValue("@limit",request.DailySendingLimit);await cmd.ExecuteNonQueryAsync(token);}
  public Task<bool> ArchiveMailboxAsync(Guid id,CancellationToken token)=>SetMailboxStateAsync(id,null,"disabled",token);
  public async Task<bool> RemoveMailboxAsync(Guid id,CancellationToken token)
  {await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("UPDATE app_config.mailpool_mailboxes SET status='removed',updated_at=SYSUTCDATETIME() WHERE id=@id AND status<>'removed'",c);cmd.Parameters.AddWithValue("@id",id);return await cmd.ExecuteNonQueryAsync(token)==1;}
  private async Task<bool> SetMailboxStateAsync(Guid id,int? limit,string status,CancellationToken token)
  {
    const string sql="""
      IF NOT EXISTS(SELECT 1 FROM app_config.mailpool_mailboxes WHERE id=@id)
      BEGIN SELECT CAST(0 AS bit); RETURN; END;
      IF @status='disabled' AND EXISTS(
        SELECT 1
        FROM lead_management.campaign_mailboxes selected
        JOIN lead_management.campaigns campaign
          ON campaign.company_id=selected.company_id AND campaign.id=selected.campaign_id
        WHERE selected.mailbox_id=@id AND selected.is_active=1 AND campaign.status='running'
          AND NOT EXISTS(
            SELECT 1
            FROM lead_management.campaign_mailboxes alternative
            JOIN app_config.mailpool_mailboxes mailbox
              ON mailbox.company_id=alternative.company_id AND mailbox.id=alternative.mailbox_id
             AND mailbox.status='connected'
            WHERE alternative.company_id=selected.company_id
              AND alternative.campaign_id=selected.campaign_id
              AND alternative.is_active=1 AND alternative.mailbox_id<>@id))
        THROW 51020,'Pause or stop the affected campaign before disabling its last usable mailbox.',1;
      UPDATE app_config.mailpool_mailboxes
      SET daily_sending_limit=COALESCE(@limit,daily_sending_limit),status=@status,updated_at=SYSUTCDATETIME()
      WHERE id=@id;
      SELECT CAST(1 AS bit);
      """;
    await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);
    cmd.Parameters.AddWithValue("@id",id);cmd.Parameters.AddWithValue("@limit",(object?)limit??DBNull.Value);cmd.Parameters.AddWithValue("@status",status);
    return (bool)(await cmd.ExecuteScalarAsync(token)??false);
  }
  public async Task UpdateProviderAsync(UpdateControlHubProviderRequest request,Guid actor,CancellationToken token){const string sql="UPDATE app_config.scraper_configuration SET discovery_provider=@discovery,intent_provider=@intent,primary_model=@model,google_places_api_key=COALESCE(NULLIF(@google,''),google_places_api_key),primary_api_key=COALESCE(NULLIF(@primary,''),primary_api_key),updated_by=@actor,updated_at=SYSUTCDATETIME() WHERE id=1";await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@discovery",request.DiscoveryProvider);cmd.Parameters.AddWithValue("@intent",request.IntentProvider);cmd.Parameters.AddWithValue("@model",(object?)request.PrimaryModel??DBNull.Value);cmd.Parameters.AddWithValue("@google",request.GooglePlacesApiKey??"");cmd.Parameters.AddWithValue("@primary",request.PrimaryApiKey??"");cmd.Parameters.AddWithValue("@actor",actor);await cmd.ExecuteNonQueryAsync(token);}
  private sealed record CampaignCapacityRow(long CampaignId,Guid CompanyId,string Agency,string Campaign,string Status,long CampaignSentToday,int CampaignLimit,long CompanySentToday,int CompanyLimit,Guid MailboxId,string MailboxEmail,string MailboxStatus,bool Selected,long MailboxSentToday,int MailboxLimit,long CampaignMailboxSentToday,long AssignedProspects,long WaitingProspects);
  private static string Title(string value)=>string.Join(' ',value.Split('_','-',StringSplitOptions.RemoveEmptyEntries).Select(x=>char.ToUpperInvariant(x[0])+x[1..]));
}
