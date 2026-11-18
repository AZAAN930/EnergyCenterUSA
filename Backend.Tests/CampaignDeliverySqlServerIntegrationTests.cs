using Backend.Data;
using Backend.Services;
using Microsoft.Data.SqlClient;

namespace Backend.Tests;

[CollectionDefinition(Name,DisableParallelization=true)]
public sealed class CampaignDeliverySqlCollection { public const string Name="Campaign delivery SQL"; }

[Collection(CampaignDeliverySqlCollection.Name)]
public sealed class CampaignDeliverySqlServerIntegrationTests
{
    private readonly string connectionString=Environment.GetEnvironmentVariable(SqlServerFactAttribute.ConnectionStringEnvironmentVariable)??"";

    [SqlServerFact]
    public async Task Campaign_and_resource_workers_share_the_last_available_slot()
    {
        await using var scope=await Scope.CreateAsync(connectionString,1,[1]);
        var campaign=await scope.AddCampaignAsync(10,scope.Mailboxes);await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);
        await using var c=new SqlConnection(connectionString);await c.OpenAsync();
        await using var setup=new SqlCommand("""
          DECLARE @user uniqueidentifier=(SELECT TOP(1) id FROM auth.users ORDER BY created_at);
          INSERT website_leads.company_access(company_id,enabled,updated_by) VALUES(@company,1,@user);
          INSERT website_leads.sites(company_id,name,origin,mailbox_id,enabled,created_by) VALUES(@company,'Website','https://website.example',@mailbox,1,@user);
          DECLARE @site bigint=SCOPE_IDENTITY();
          INSERT website_leads.resources(company_id,site_id,code,title,download_url,subject,body,enabled) VALUES(@company,@site,'guide','Guide','https://website.example/file','Guide','Body',1);
          SELECT @site;
          """,c);
        setup.Parameters.AddWithValue("@company",scope.CompanyId);setup.Parameters.AddWithValue("@mailbox",scope.Mailboxes[0]);
        var site=Convert.ToInt64(await setup.ExecuteScalarAsync());
        var website=new WebsiteLeadsRepository(new(connectionString));
        try
        {
            await website.Intake(scope.CompanyId,site,new("recipient@example.com","guide",Guid.NewGuid(),null),default);
            var campaignRepository=new CampaignMessageRepository(new(connectionString));
            async Task ClaimCampaign(){try{await campaignRepository.ClaimDueAsync(1,TimeSpan.FromMinutes(5),default);}catch(SqlException e)when(e.Number==1205){await campaignRepository.ClaimDueAsync(1,TimeSpan.FromMinutes(5),default);}}
            async Task ClaimWebsite(){try{await website.Claim(default);}catch(SqlException e)when(e.Number==1205){await website.Claim(default);}}
            await Task.WhenAll(ClaimCampaign(),ClaimWebsite());
            await using var check=new SqlCommand("SELECT COUNT_BIG(*) FROM website_leads.email_usage WHERE company_id=@company AND (status='sent' AND sent_at>=CONVERT(date,SYSUTCDATETIME()) OR status='processing' AND lease_until>=SYSUTCDATETIME())",c);
            check.Parameters.AddWithValue("@company",scope.CompanyId);
            Assert.Equal(1L,Convert.ToInt64(await check.ExecuteScalarAsync()));
        }
        finally
        {
            await using var clean=new SqlCommand("DELETE website_leads.delivery_attempts WHERE company_id=@company; DELETE website_leads.requests WHERE company_id=@company; DELETE website_leads.contacts WHERE company_id=@company; DELETE website_leads.resources WHERE company_id=@company; DELETE website_leads.sites WHERE company_id=@company; DELETE website_leads.company_access WHERE company_id=@company;",c);clean.Parameters.AddWithValue("@company",scope.CompanyId);await clean.ExecuteNonQueryAsync();
        }
    }

    [SqlServerFact]
    public async Task Replied_KPI_counts_each_prospect_once_and_keeps_other_totals()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[100]);
        var campaign=await scope.AddCampaignAsync(100,scope.Mailboxes);
        var secondCampaign=await scope.AddCampaignAsync(100,scope.Mailboxes);
        var replied=await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);
        var bounced=await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);
        await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);
        await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();
        await using(var setup=new SqlCommand("""
            UPDATE lead_management.campaign_enrollments SET status=CASE WHEN id=@replied THEN 'replied' ELSE 'bounced' END,completed_at=SYSUTCDATETIME()
            WHERE company_id=@company AND id IN(@replied,@bounced);
            UPDATE p SET status=CASE WHEN e.id=@replied THEN 'Email Opened' ELSE 'Email Sent' END
            FROM lead_management.prospects p JOIN lead_management.campaign_enrollments e ON e.company_id=p.company_id AND e.prospect_id=p.id
            WHERE p.company_id=@company AND e.id IN(@replied,@bounced);
            INSERT lead_management.campaign_enrollments(company_id,campaign_id,prospect_id,status,current_step,mailbox_id,completed_at)
            SELECT company_id,@secondCampaign,prospect_id,'replied',0,mailbox_id,SYSUTCDATETIME()
            FROM lead_management.campaign_enrollments WHERE company_id=@company AND id=@replied;
            """,connection))
        {
            setup.Parameters.AddWithValue("@company",scope.CompanyId);setup.Parameters.AddWithValue("@replied",replied);
            setup.Parameters.AddWithValue("@bounced",bounced);setup.Parameters.AddWithValue("@secondCampaign",secondCampaign);
            await setup.ExecuteNonQueryAsync();
        }
        var repository=new ProspectsRepository(new(connectionString),Microsoft.Extensions.Logging.Abstractions.NullLogger<ProspectsRepository>.Instance,new TestTenantContext(scope.CompanyId));
        var page=await repository.GetPageAsync(1,20,null,null,"name",null,null,null,null,null,"replied",null,default);
        Assert.Single(page.Items);Assert.Equal(1,page.TotalCount);Assert.Equal(1,page.RepliesToHandleCount);
        Assert.Equal(1,page.FollowUpNeededCount);Assert.Equal(2,page.NoResponseCount);Assert.Equal(1,page.EngagedOpenedCount);
        var otherOwner=await repository.GetPageAsync(1,20,null,null,"name",null,null,null,null,null,"replied",Guid.NewGuid(),default);
        Assert.Empty(otherOwner.Items);Assert.Equal(0,otherOwner.RepliesToHandleCount);
    }

    [SqlServerFact]
    public async Task Company_limit_applies_across_all_mailboxes()
    {
        await using var scope=await Scope.CreateAsync(connectionString,companyLimit:1,mailboxLimits:[10,10]);
        var campaign=await scope.AddCampaignAsync(10,[scope.Mailboxes[0],scope.Mailboxes[1]]);
        await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);await scope.AddMessageAsync(campaign,scope.Mailboxes[1]);

        var repository=new CampaignMessageRepository(new(connectionString));
        var first=await repository.ClaimDueAsync(10,TimeSpan.FromMinutes(5),default);
        var second=await repository.ClaimDueAsync(10,TimeSpan.FromMinutes(5),default);

        Assert.Single(first);Assert.Empty(second);
    }

    [SqlServerFact]
    public async Task Mailbox_limit_applies_across_all_campaigns()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[1]);
        var firstCampaign=await scope.AddCampaignAsync(10,[scope.Mailboxes[0]]);
        var secondCampaign=await scope.AddCampaignAsync(10,[scope.Mailboxes[0]]);
        await scope.AddMessageAsync(firstCampaign,scope.Mailboxes[0]);await scope.AddMessageAsync(secondCampaign,scope.Mailboxes[0]);

        var repository=new CampaignMessageRepository(new(connectionString));
        Assert.Single(await repository.ClaimDueAsync(10,TimeSpan.FromMinutes(5),default));
        Assert.Empty(await repository.ClaimDueAsync(10,TimeSpan.FromMinutes(5),default));
    }

    [SqlServerFact]
    public async Task Campaign_limit_applies_across_all_selected_mailboxes()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[10,10]);
        var campaign=await scope.AddCampaignAsync(1,scope.Mailboxes);
        await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);await scope.AddMessageAsync(campaign,scope.Mailboxes[1]);

        var repository=new CampaignMessageRepository(new(connectionString));
        Assert.Single(await repository.ClaimDueAsync(10,TimeSpan.FromMinutes(5),default));
        Assert.Empty(await repository.ClaimDueAsync(10,TimeSpan.FromMinutes(5),default));
    }

    [SqlServerFact]
    public async Task Concurrent_workers_cannot_exceed_any_limit()
    {
        await using var scope=await Scope.CreateAsync(connectionString,2,[2,2]);
        var campaign=await scope.AddCampaignAsync(2,scope.Mailboxes);
        for(var i=0;i<8;i++)await scope.AddMessageAsync(campaign,scope.Mailboxes[i%2]);
        var repository=new CampaignMessageRepository(new(connectionString));

        var claims=await Task.WhenAll(Enumerable.Range(0,6).Select(_=>repository.ClaimDueAsync(10,TimeSpan.FromMinutes(5),default)));

        Assert.Equal(2,claims.Sum(batch=>batch.Count));
        Assert.Equal(2,claims.SelectMany(batch=>batch).Select(claim=>claim.MessageId).Distinct().Count());
    }

    [SqlServerFact]
    public async Task New_prospects_rotate_fairly_between_selected_mailboxes()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[100,100,100]);
        var campaign=await scope.AddCampaignAsync(100,scope.Mailboxes);
        for(var i=0;i<6;i++)await scope.AddMessageAsync(campaign,null);
        var repository=new CampaignMessageRepository(new(connectionString));
        for(var i=0;i<6;i++)Assert.Single(await repository.ClaimDueAsync(1,TimeSpan.FromMinutes(5),default));

        var counts=await scope.AssignmentCountsAsync(campaign);

        Assert.Equal([2,2,2],counts.Order().ToArray());
    }

    [SqlServerFact]
    public async Task Unsent_preassignments_rebalance_when_more_mailboxes_are_available()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[100,100,100]);
        var campaign=await scope.AddCampaignAsync(100,scope.Mailboxes);
        for(var i=0;i<6;i++)await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);
        var repository=new CampaignMessageRepository(new(connectionString));
        for(var i=0;i<6;i++)Assert.Single(await repository.ClaimDueAsync(1,TimeSpan.FromMinutes(5),default));

        var counts=await scope.AssignmentCountsAsync(campaign);

        Assert.Equal([2,2,2],counts.Order().ToArray());
    }

    [SqlServerFact]
    public async Task Mailbox_assignment_is_weighted_by_daily_capacity()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[30,10]);
        var campaign=await scope.AddCampaignAsync(100,scope.Mailboxes);
        for(var i=0;i<4;i++)await scope.AddMessageAsync(campaign,null);
        var repository=new CampaignMessageRepository(new(connectionString));
        for(var i=0;i<4;i++)Assert.Single(await repository.ClaimDueAsync(1,TimeSpan.FromMinutes(5),default));

        var counts=await scope.AssignmentCountsAsync(campaign);

        Assert.Equal([1,3],counts.Order().ToArray());
    }

    [SqlServerFact]
    public async Task Follow_ups_retain_the_original_mailbox()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[100,100]);
        var campaign=await scope.AddCampaignAsync(100,scope.Mailboxes,steps:2);
        await scope.AddFollowUpAsync(campaign,scope.Mailboxes[0]);
        var repository=new CampaignMessageRepository(new(connectionString));

        var claim=Assert.Single(await repository.ClaimDueAsync(1,TimeSpan.FromMinutes(5),default));
        var delivery=await repository.GetDeliveryAsync(claim,default);

        Assert.NotNull(delivery);Assert.Equal(scope.Mailboxes[0],delivery.MailboxId);
    }

    [SqlServerFact]
    public async Task Reply_marks_the_prospect_and_campaign_recipient_open_once()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[100]);
        var campaign=await scope.AddCampaignAsync(100,scope.Mailboxes,steps:2);
        var enrollment=await scope.AddFollowUpAsync(campaign,scope.Mailboxes[0]);
        var prospect=await scope.ProspectForEnrollmentAsync(enrollment);
        var repository=new CampaignMessageRepository(new(connectionString));

        await repository.StopAsync(scope.CompanyId,prospect,"replied","Prospect replied.",default);
        await repository.StopAsync(scope.CompanyId,prospect,"replied","Duplicate reply signal.",default);

        var result=await scope.ReplyOpenStateAsync(campaign,prospect);
        Assert.True(result.OpenedAt.HasValue);
        Assert.Equal("Email Opened",result.Status);
        Assert.Equal(1,result.OpenCount);
    }

    [SqlServerFact]
    public async Task Unsent_prospect_switches_from_disconnected_mailbox()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[100,100]);
        var campaign=await scope.AddCampaignAsync(100,scope.Mailboxes);
        var enrollment=await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);
        await scope.SetMailboxStatusAsync(scope.Mailboxes[0],"disabled");
        var repository=new CampaignMessageRepository(new(connectionString));

        Assert.Single(await repository.ClaimDueAsync(1,TimeSpan.FromMinutes(5),default));
        Assert.Equal(scope.Mailboxes[1],await scope.EnrollmentMailboxAsync(enrollment));
    }

    [SqlServerFact]
    public async Task Unsent_prospect_switches_from_full_mailbox()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[0,100]);
        var campaign=await scope.AddCampaignAsync(100,scope.Mailboxes);
        var enrollment=await scope.AddMessageAsync(campaign,scope.Mailboxes[0]);
        var repository=new CampaignMessageRepository(new(connectionString));

        Assert.Single(await repository.ClaimDueAsync(1,TimeSpan.FromMinutes(5),default));
        Assert.Equal(scope.Mailboxes[1],await scope.EnrollmentMailboxAsync(enrollment));
    }

    [SqlServerFact]
    public async Task Mailboxes_never_appear_across_company_boundaries()
    {
        await using var first=await Scope.CreateAsync(connectionString,100,[100]);
        await using var second=await Scope.CreateAsync(connectionString,100,[100]);
        var repository=new ConnectedMailboxRepository(new(connectionString),new TestTenantContext(first.CompanyId),null!);

        var visible=await repository.GetAllAsync(default);

        Assert.Contains(visible,item=>item.Id==first.Mailboxes[0]);
        Assert.DoesNotContain(visible,item=>item.Id==second.Mailboxes[0]);
    }

    [SqlServerFact]
    public async Task One_mailbox_cannot_belong_to_multiple_companies()
    {
        await using var scope=await Scope.CreateAsync(connectionString,100,[100]);

        var error=await Assert.ThrowsAsync<SqlException>(scope.InsertSameAddressForAnotherCompanyAsync);

        Assert.True(error.Number is 2601 or 2627,$"Expected a unique-index violation, received SQL {error.Number}.");
    }

    private sealed class Scope:IAsyncDisposable
    {
        private readonly string connectionString;private readonly Guid userId;
        public Guid CompanyId{get;}public Guid[] Mailboxes{get;}
        private Scope(string connectionString,Guid userId,Guid companyId,Guid[] mailboxes){this.connectionString=connectionString;this.userId=userId;CompanyId=companyId;Mailboxes=mailboxes;}

        public static async Task<Scope> CreateAsync(string connectionString,int companyLimit,int[] mailboxLimits)
        {
            await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();
            await using(var guard=new SqlCommand("SELECT DB_NAME(),CASE WHEN COL_LENGTH('lead_management.campaign_mailboxes','is_active') IS NULL THEN 0 ELSE 1 END",connection))
            await using(var reader=await guard.ExecuteReaderAsync()){Assert.True(await reader.ReadAsync());Assert.Contains("test",reader.GetString(0),StringComparison.OrdinalIgnoreCase);Assert.Equal(1,reader.GetInt32(1));}
            var userId=(Guid)(await new SqlCommand("SELECT TOP(1) id FROM auth.users ORDER BY created_at",connection).ExecuteScalarAsync())!;
            var companyId=Guid.NewGuid();var suffix=companyId.ToString("N");
            await using(var company=new SqlCommand("INSERT auth.companies(id,name,slug,status,created_by,daily_email_limit) VALUES(@id,@name,@slug,'active',@user,@limit)",connection)){company.Parameters.AddWithValue("@id",companyId);company.Parameters.AddWithValue("@name",$"Delivery test {suffix}");company.Parameters.AddWithValue("@slug",$"delivery-{suffix}");company.Parameters.AddWithValue("@user",userId);company.Parameters.AddWithValue("@limit",companyLimit);await company.ExecuteNonQueryAsync();}
            var mailboxes=new List<Guid>();
            for(var i=0;i<mailboxLimits.Length;i++){var id=Guid.NewGuid();mailboxes.Add(id);await using var mailbox=new SqlCommand("INSERT app_config.mailpool_mailboxes(id,company_id,email_address,sender_name,imap_host,imap_port,imap_security,imap_username,imap_password_encrypted,smtp_host,smtp_port,smtp_security,use_imap_credentials,status,tested_at,created_by,daily_sending_limit) VALUES(@id,@company,@email,'Test','imap.test',993,'ssl_tls',@email,'x','smtp.test',587,'starttls',1,'connected',SYSUTCDATETIME(),@user,@limit)",connection);mailbox.Parameters.AddWithValue("@id",id);mailbox.Parameters.AddWithValue("@company",companyId);mailbox.Parameters.AddWithValue("@email",$"delivery-{i}-{suffix}@example.test");mailbox.Parameters.AddWithValue("@user",userId);mailbox.Parameters.AddWithValue("@limit",mailboxLimits[i]);await mailbox.ExecuteNonQueryAsync();}
            return new(connectionString,userId,companyId,mailboxes.ToArray());
        }

        public async Task<long> AddCampaignAsync(int limit,IReadOnlyList<Guid> mailboxes,int steps=1)
        {
            await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();
            await using var command=new SqlCommand("INSERT lead_management.campaigns(company_id,owner_user_id,mailbox_id,name,status,audience_type,audience_definition,sending_timezone,sending_days,sending_start_time,sending_end_time,scheduled_at,launched_at,daily_send_limit,min_send_interval_seconds) OUTPUT inserted.id VALUES(@company,@user,@mailbox,@name,'running','all_eligible','{}','UTC',127,'00:00','23:59',SYSUTCDATETIME(),SYSUTCDATETIME(),@limit,0)",connection);command.Parameters.AddWithValue("@company",CompanyId);command.Parameters.AddWithValue("@user",userId);command.Parameters.AddWithValue("@mailbox",mailboxes[0]);command.Parameters.AddWithValue("@name",$"Test {Guid.NewGuid():N}");command.Parameters.AddWithValue("@limit",limit);var campaign=Convert.ToInt64(await command.ExecuteScalarAsync());
            for(var i=0;i<mailboxes.Count;i++){await using var mapping=new SqlCommand("INSERT lead_management.campaign_mailboxes(company_id,campaign_id,mailbox_id,selection_order,is_active) VALUES(@company,@campaign,@mailbox,@order,1)",connection);mapping.Parameters.AddWithValue("@company",CompanyId);mapping.Parameters.AddWithValue("@campaign",campaign);mapping.Parameters.AddWithValue("@mailbox",mailboxes[i]);mapping.Parameters.AddWithValue("@order",i+1);await mapping.ExecuteNonQueryAsync();}
            for(var i=1;i<=steps;i++){await using var step=new SqlCommand("INSERT lead_management.campaign_steps(company_id,campaign_id,position,delay_minutes,subject,html_body,plain_text_body) VALUES(@company,@campaign,@position,0,'Subject','<p>Body</p>','Body')",connection);step.Parameters.AddWithValue("@company",CompanyId);step.Parameters.AddWithValue("@campaign",campaign);step.Parameters.AddWithValue("@position",i);await step.ExecuteNonQueryAsync();}return campaign;
        }

        public async Task<long> AddMessageAsync(long campaign,Guid? mailbox)
        {
            await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();var suffix=Guid.NewGuid().ToString("N");
            await using var prospect=new SqlCommand("DECLARE @ids TABLE(id bigint); INSERT lead_management.prospects(name,type,email,normalized_email,company_id,owner_user_id) OUTPUT inserted.id INTO @ids VALUES('Test','Test',@email,@email,@company,@user); SELECT id FROM @ids",connection);prospect.Parameters.AddWithValue("@email",$"{suffix}@example.test");prospect.Parameters.AddWithValue("@company",CompanyId);prospect.Parameters.AddWithValue("@user",userId);var prospectId=Convert.ToInt64(await prospect.ExecuteScalarAsync());
            await using var enrollment=new SqlCommand("INSERT lead_management.campaign_enrollments(company_id,campaign_id,prospect_id,status,current_step,next_send_at,mailbox_id) OUTPUT inserted.id VALUES(@company,@campaign,@prospect,'active',0,SYSUTCDATETIME(),@mailbox)",connection);enrollment.Parameters.AddWithValue("@company",CompanyId);enrollment.Parameters.AddWithValue("@campaign",campaign);enrollment.Parameters.AddWithValue("@prospect",prospectId);enrollment.Parameters.AddWithValue("@mailbox",(object?)mailbox??DBNull.Value);var enrollmentId=Convert.ToInt64(await enrollment.ExecuteScalarAsync());
            await using var message=new SqlCommand("INSERT lead_management.campaign_messages(company_id,campaign_id,enrollment_id,step_id,status,scheduled_at) SELECT @company,@campaign,@enrollment,id,'pending',DATEADD(minute,-1,SYSUTCDATETIME()) FROM lead_management.campaign_steps WHERE company_id=@company AND campaign_id=@campaign AND position=1",connection);message.Parameters.AddWithValue("@company",CompanyId);message.Parameters.AddWithValue("@campaign",campaign);message.Parameters.AddWithValue("@enrollment",enrollmentId);await message.ExecuteNonQueryAsync();return enrollmentId;
        }

        public async Task<long> AddFollowUpAsync(long campaign,Guid mailbox)
        {
            var enrollment=await AddMessageAsync(campaign,mailbox);await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();
            await using var command=new SqlCommand("UPDATE lead_management.campaign_messages SET status='sent',sent_at=DATEADD(minute,-2,SYSUTCDATETIME()),provider_message_id=@provider WHERE enrollment_id=@enrollment; INSERT lead_management.campaign_messages(company_id,campaign_id,enrollment_id,step_id,status,scheduled_at) SELECT @company,@campaign,@enrollment,id,'pending',DATEADD(minute,-1,SYSUTCDATETIME()) FROM lead_management.campaign_steps WHERE company_id=@company AND campaign_id=@campaign AND position=2;",connection);command.Parameters.AddWithValue("@provider",Guid.NewGuid().ToString("N"));command.Parameters.AddWithValue("@enrollment",enrollment);command.Parameters.AddWithValue("@company",CompanyId);command.Parameters.AddWithValue("@campaign",campaign);await command.ExecuteNonQueryAsync();
            return enrollment;
        }

        public async Task<long> ProspectForEnrollmentAsync(long enrollment){await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();await using var command=new SqlCommand("SELECT prospect_id FROM lead_management.campaign_enrollments WHERE id=@id",connection);command.Parameters.AddWithValue("@id",enrollment);return Convert.ToInt64(await command.ExecuteScalarAsync());}
        public async Task<(string Status,DateTimeOffset? OpenedAt,int OpenCount)> ReplyOpenStateAsync(long campaign,long prospect){await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();await using var command=new SqlCommand("SELECT prospect.status,prospect.opened_at,(SELECT COUNT(*) FROM lead_management.campaign_tracking_events tracking JOIN lead_management.campaign_messages message ON message.company_id=tracking.company_id AND message.id=tracking.message_id JOIN lead_management.campaign_enrollments enrollment ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id WHERE enrollment.prospect_id=prospect.id AND message.campaign_id=@campaign AND tracking.event_type='open') FROM lead_management.prospects prospect WHERE prospect.company_id=@company AND prospect.id=@prospect",connection);command.Parameters.AddWithValue("@campaign",campaign);command.Parameters.AddWithValue("@company",CompanyId);command.Parameters.AddWithValue("@prospect",prospect);await using var reader=await command.ExecuteReaderAsync();Assert.True(await reader.ReadAsync());return(reader.GetString(0),reader.IsDBNull(1)?null:reader.GetFieldValue<DateTimeOffset>(1),reader.GetInt32(2));}

        public async Task<int[]> AssignmentCountsAsync(long campaign){await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();await using var command=new SqlCommand("SELECT COUNT(*) FROM lead_management.campaign_enrollments WHERE company_id=@company AND campaign_id=@campaign GROUP BY mailbox_id",connection);command.Parameters.AddWithValue("@company",CompanyId);command.Parameters.AddWithValue("@campaign",campaign);await using var reader=await command.ExecuteReaderAsync();var counts=new List<int>();while(await reader.ReadAsync())counts.Add(reader.GetInt32(0));return counts.ToArray();}
        public async Task<Guid?> EnrollmentMailboxAsync(long enrollment){await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();await using var command=new SqlCommand("SELECT mailbox_id FROM lead_management.campaign_enrollments WHERE id=@id",connection);command.Parameters.AddWithValue("@id",enrollment);return await command.ExecuteScalarAsync() as Guid?;}
        public async Task SetMailboxStatusAsync(Guid mailbox,string status){await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();await using var command=new SqlCommand("UPDATE app_config.mailpool_mailboxes SET status=@status WHERE id=@id",connection);command.Parameters.AddWithValue("@id",mailbox);command.Parameters.AddWithValue("@status",status);await command.ExecuteNonQueryAsync();}
        public async Task InsertSameAddressForAnotherCompanyAsync()
        {
            await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();var other=Guid.NewGuid();var slug=$"duplicate-{other:N}";
            try
            {
                await using(var company=new SqlCommand("INSERT auth.companies(id,name,slug,status,created_by) VALUES(@id,'Duplicate owner',@slug,'active',@user)",connection)){company.Parameters.AddWithValue("@id",other);company.Parameters.AddWithValue("@slug",slug);company.Parameters.AddWithValue("@user",userId);await company.ExecuteNonQueryAsync();}
                await using var duplicate=new SqlCommand("INSERT app_config.mailpool_mailboxes(id,company_id,email_address,sender_name,imap_host,imap_port,imap_security,imap_username,imap_password_encrypted,smtp_host,smtp_port,smtp_security,use_imap_credentials,status,tested_at,created_by,daily_sending_limit) SELECT NEWID(),@other,email_address,'Test','imap.test',993,'ssl_tls',email_address,'x','smtp.test',587,'starttls',1,'connected',SYSUTCDATETIME(),@user,100 FROM app_config.mailpool_mailboxes WHERE id=@mailbox",connection);duplicate.Parameters.AddWithValue("@other",other);duplicate.Parameters.AddWithValue("@user",userId);duplicate.Parameters.AddWithValue("@mailbox",Mailboxes[0]);await duplicate.ExecuteNonQueryAsync();
            }
            finally
            {
                await using var cleanup=new SqlCommand("DELETE FROM app_config.mailpool_mailboxes WHERE company_id=@company;DELETE FROM auth.companies WHERE id=@company",connection);cleanup.Parameters.AddWithValue("@company",other);await cleanup.ExecuteNonQueryAsync();
            }
        }

        public async ValueTask DisposeAsync(){await using var connection=new SqlConnection(connectionString);await connection.OpenAsync();await using var command=new SqlCommand("DELETE FROM lead_management.campaign_messages WHERE company_id=@company;DELETE FROM lead_management.campaign_enrollments WHERE company_id=@company;DELETE FROM lead_management.campaign_steps WHERE company_id=@company;DELETE FROM lead_management.campaign_mailboxes WHERE company_id=@company;DELETE FROM lead_management.campaigns WHERE company_id=@company;DELETE FROM lead_management.prospects WHERE company_id=@company;DELETE FROM app_config.mailpool_mailboxes WHERE company_id=@company;DELETE FROM lead_management.activity_logs WHERE company_id=@company; DELETE FROM lead_management.realtime_events WHERE company_id=@company; DELETE FROM auth.companies WHERE id=@company;",connection);command.Parameters.AddWithValue("@company",CompanyId);await command.ExecuteNonQueryAsync();}
    }
}
