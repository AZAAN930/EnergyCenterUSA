using Backend.Contracts;
using Backend.Data;
using Microsoft.Data.SqlClient;
using System.Net;
using System.Net.Http.Json;
using Backend.Controllers;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Configuration;
using Backend.Security;
using Backend.Services;
using System.Security.Claims;
using System.Net.Http.Headers;

namespace Backend.Tests;

[Collection(CampaignDeliverySqlCollection.Name)]
public sealed class WebsiteLeadsSqlServerTests
{
    [SqlServerFact]
    public async Task Company_access_and_role_permissions_control_sidebar_without_a_user_module_assignment()
    {
        await using var f=await Fixture.Create();await f.Enable();
        foreach(var canRead in new[]{true,false})
        {
            var permissions=new HashSet<string>();if(canRead)permissions.Add("website_leads.read");
            var tenant=new TenantContext(f.Company,"Website test","website-test",f.User,false,"manager",permissions);
            await using var app=new WebsiteApplication(tenant);using var client=app.CreateClient();
            var jwt=new JwtTokenService(new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string,string?>{
                ["Jwt:Key"]="website-intake-test-key-at-least-32-characters",["Jwt:Issuer"]="ECUSA.Api",["Jwt:Audience"]="ECUSA.Frontend"}).Build());
            client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",jwt.Create(new AuthUser(f.User,"test@example.invalid","test","Test",["manager"],[],false),Guid.NewGuid()));
            var capability=await client.GetFromJsonAsync<System.Text.Json.JsonElement>("/api/website-leads/capability");
            Assert.Equal(canRead,capability.GetProperty("enabled").GetBoolean());
            Assert.False(capability.GetProperty("canManage").GetBoolean());
            Assert.Equal(canRead?HttpStatusCode.OK:HttpStatusCode.Forbidden,(await client.GetAsync("/api/website-leads/requests")).StatusCode);
            Assert.Equal(HttpStatusCode.Forbidden,(await client.GetAsync("/api/website-leads/setup")).StatusCode);
            if(canRead)
            {
                await f.Repository.SetAccess(f.Company,false,f.User,default);
                capability=await client.GetFromJsonAsync<System.Text.Json.JsonElement>("/api/website-leads/capability");
                Assert.False(capability.GetProperty("enabled").GetBoolean());
                await f.Enable();
            }
        }
    }
    private static string Connection
    {
        get
        {
            var value=Environment.GetEnvironmentVariable(SqlServerFactAttribute.ConnectionStringEnvironmentVariable)!;
            if(!new SqlConnectionStringBuilder(value).InitialCatalog.Contains("test",StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("A disposable test database is required.");
            return value;
        }
    }
    [SqlServerFact]
    public async Task Http_intake_saves_only_for_an_enabled_authenticated_website_and_revoked_keys_stop_working()
    {
        await using var f=await Fixture.Create();await f.Enable();
        var key=await f.Repository.RotateKey(f.Company,f.Site,f.User,default);
        await using var application=new WebsiteApplication();
        using var client=application.CreateClient();
        client.DefaultRequestHeaders.Add("X-Website-Key",key);client.DefaultRequestHeaders.Add("X-Website-Origin","https://website.example");
        Assert.Equal(HttpStatusCode.Unauthorized,(await client.PutAsJsonAsync($"/api/control-hub/website-leads/{f.Company}",new{enabled=true})).StatusCode);
        var request=new WebsiteIntakeRequest("one@example.com","guide",Guid.NewGuid(),null);
        await f.Repository.SetAccess(f.Company,false,f.User,default);
        var capability=await client.GetFromJsonAsync<System.Text.Json.JsonElement>("/api/website-resources/capability");
        Assert.False(capability.GetProperty("available").GetBoolean());
        Assert.Equal(HttpStatusCode.Unauthorized,(await client.PostAsJsonAsync("/api/website-resources/requests",request)).StatusCode);
        await f.Repository.SetAccess(f.Company,true,f.User,default);
        capability=await client.GetFromJsonAsync<System.Text.Json.JsonElement>("/api/website-resources/capability");
        Assert.True(capability.GetProperty("available").GetBoolean());
        var response=await client.PostAsJsonAsync("/api/website-resources/requests",request);
        Assert.Equal(HttpStatusCode.Accepted,response.StatusCode);
        Assert.Equal(1,await f.Number("SELECT COUNT(*) FROM website_leads.requests WHERE company_id=@company"));
        await f.Repository.RevokeKey(f.Company,f.Site,f.User,default);
        Assert.Equal(HttpStatusCode.Unauthorized,(await client.PostAsJsonAsync("/api/website-resources/requests",request)).StatusCode);
    }
    [SqlServerFact]
    public async Task Disabled_module_stops_waiting_requests_and_existing_restrictions_block_delivery()
    {
        await using var f=await Fixture.Create();await f.Enable();
        await f.Repository.Intake(f.Company,f.Site,new("one@example.com","guide",Guid.NewGuid(),null),default);
        await f.Repository.SetAccess(f.Company,false,f.User,default);
        Assert.Null(await f.Repository.Claim(default));
        await f.Enable();
        await f.Execute("INSERT lead_management.unsubscribe_emails(company_id,email,source,token_id) VALUES(@company,'one@example.com','Test',NEWID())");
        Assert.Null(await f.Repository.Claim(default));
        Assert.Equal(1,await f.Number("SELECT COUNT(*) FROM website_leads.requests WHERE company_id=@company AND status='blocked'"));
        await f.Execute("DELETE lead_management.unsubscribe_emails WHERE company_id=@company");
    }
    [SqlServerFact]
    public async Task Keys_require_enabled_company_and_matching_website_and_can_be_revoked()
    {
        await using var f=await Fixture.Create();
        Assert.False(await f.Repository.Enabled(f.Company,default));
        await f.Repository.SetAccess(f.Company,true,f.User,default);
        var access=await f.Repository.AccessList(default);
        var displayed=Assert.Single(access.EnumerateArray().Where(row=>row.GetProperty("id").GetString()==f.Company.ToString()));
        Assert.True(displayed.GetProperty("enabled").GetBoolean());
        var key=await f.Repository.RotateKey(f.Company,f.Site,f.User,default);
        Assert.NotNull(await f.Repository.Authenticate(key,"https://website.example",default));
        Assert.Null(await f.Repository.Authenticate(key,"https://other.example",default));
        await f.Repository.SetAccess(f.Company,false,f.User,default);
        Assert.Null(await f.Repository.Authenticate(key,"https://website.example",default));
        await f.Repository.SetAccess(f.Company,true,f.User,default);
        await f.Repository.RevokeKey(f.Company,f.Site,f.User,default);
        Assert.Null(await f.Repository.Authenticate(key,"https://website.example",default));
    }
    [SqlServerFact]
    public async Task Duplicate_submissions_save_one_contact_and_request_with_immutable_email_content()
    {
        await using var f=await Fixture.Create();await f.Enable();
        var request=new WebsiteIntakeRequest(" Person@example.com ","guide",Guid.NewGuid(),new(){["utm_source"]="campaign"});
        await Task.WhenAll(f.Repository.Intake(f.Company,f.Site,request,default),f.Repository.Intake(f.Company,f.Site,request,default));
        Assert.Equal(1,await f.Number("SELECT COUNT(*) FROM website_leads.requests WHERE company_id=@company"));
        Assert.Equal(1,await f.Number("SELECT COUNT(*) FROM website_leads.contacts WHERE company_id=@company"));
        await f.Execute("UPDATE website_leads.resources SET body='Changed later' WHERE company_id=@company");
        var delivery=await f.Repository.Claim(default);Assert.NotNull(delivery);
        Assert.Equal("Original {{download_url}}",delivery.Body);Assert.Equal("person@example.com",delivery.Email);
        await f.Repository.Complete(delivery,"sent",null,"test-message",default);
        Assert.Equal(1,await f.Number("SELECT COUNT(*) FROM website_leads.delivery_attempts WHERE company_id=@company AND result='sent'"));
    }
    [SqlServerFact]
    public async Task Different_companies_cannot_reference_each_others_accounts_or_resources()
    {
        await using var first=await Fixture.Create();await using var second=await Fixture.Create();await first.Enable();
        var exception=await Assert.ThrowsAsync<SqlException>(()=>first.Repository.SaveSite(first.Company,0,new("Wrong account","https://other.example",second.Mailbox,true,null),first.User,default));
        Assert.Equal(51000,exception.Number);
        var rows=await first.Repository.Setup(first.Company,default);
        Assert.DoesNotContain(second.Mailbox.ToString(),rows.ToString());
        Assert.ThrowsAny<Exception>(()=>rows[0].GetProperty("unknown"));
        await Assert.ThrowsAsync<SqlException>(()=>first.Repository.SaveResource(first.Company,0,new(second.Site,"wrong","Wrong","https://website.example/file","Subject","Body",true,null),first.User,default));
    }
    [SqlServerFact]
    public async Task Reserved_resource_email_uses_the_same_capacity_as_campaigns()
    {
        await using var f=await Fixture.Create(limit:1);await f.Enable();
        await f.Repository.Intake(f.Company,f.Site,new("one@example.com","guide",Guid.NewGuid(),null),default);
        await f.Repository.Intake(f.Company,f.Site,new("two@example.com","guide",Guid.NewGuid(),null),default);
        var first=await f.Repository.Claim(default);Assert.NotNull(first);
        Assert.Null(await f.Repository.Claim(default));
        Assert.Equal(1,await f.Number("SELECT COUNT(*) FROM website_leads.requests WHERE company_id=@company AND status='account_limit'"));
        var campaigns=new CampaignsRepository(new(Connection),new TestTenantContext(f.Company));
        var usage=await campaigns.GetDailyEmailUsageAsync(default);
        Assert.Equal(1,usage.UsedToday);
        await f.Repository.Complete(first,"sent",null,"test-id",default);
    }
    [SqlServerFact]
    public async Task Expired_delivery_requires_review_instead_of_duplicate_sending()
    {
        await using var f=await Fixture.Create();await f.Enable();
        await f.Repository.Intake(f.Company,f.Site,new("one@example.com","guide",Guid.NewGuid(),null),default);
        Assert.NotNull(await f.Repository.Claim(default));
        await f.Execute("UPDATE website_leads.requests SET lease_until=DATEADD(minute,-1,SYSUTCDATETIME()) WHERE company_id=@company");
        Assert.Null(await f.Repository.Claim(default));
        Assert.Equal(1,await f.Number("SELECT COUNT(*) FROM website_leads.requests WHERE company_id=@company AND status='needs_review'"));
        Assert.Equal(1,await f.Number("SELECT COUNT(*) FROM website_leads.email_usage WHERE company_id=@company AND status='sent'"));
        var rows=await f.Repository.Leads(f.Company,1,"","needs_review",default);
        var lead=rows[0].GetProperty("items")[0];
        await f.Repository.Resolve(f.Company,lead.GetProperty("id").GetInt64(),new(false,lead.GetProperty("version").GetString()!),f.User,default);
        Assert.Equal(0,await f.Number("SELECT COUNT(*) FROM website_leads.email_usage WHERE company_id=@company AND status='sent'"));
    }
    private sealed class Fixture:IAsyncDisposable
    {
        public Guid Company=Guid.NewGuid(),User,Mailbox=Guid.NewGuid();public long Site;
        public WebsiteLeadsRepository Repository=new(new(Connection));
        public static async Task<Fixture> Create(int limit=100)
        {
            var f=new Fixture();await using var c=new SqlConnection(Connection);await c.OpenAsync();
            await using(var user=new SqlCommand("SELECT TOP(1) id FROM auth.users ORDER BY created_at",c))f.User=(Guid)(await user.ExecuteScalarAsync())!;
            await f.Execute("""
              INSERT auth.companies(id,name,slug,status,daily_email_limit) VALUES(@company,'Website test',CONVERT(varchar(36),@company),'active',1000);
              INSERT app_config.mailpool_mailboxes(id,company_id,email_address,sender_name,imap_host,imap_port,imap_security,imap_username,imap_password_encrypted,smtp_host,smtp_port,smtp_security,use_imap_credentials,status,tested_at,created_by,daily_sending_limit)
              VALUES(@mailbox,@company,CONCAT(CONVERT(varchar(36),@mailbox),'@example.invalid'),'Test','example.invalid',993,'ssl_tls','test','not-real','example.invalid',587,'starttls',1,'connected',SYSUTCDATETIME(),@user,@limit);
              """,("@limit",limit));
            var saved=await f.Repository.SaveSite(f.Company,0,new("Test","https://website.example",f.Mailbox,true,null),f.User,default);
            f.Site=saved[0].GetProperty("id").GetInt64();
            await f.Repository.SaveResource(f.Company,0,new(f.Site,"guide","Guide","https://website.example/download","Your guide","Original {{download_url}}",true,null),f.User,default);
            return f;
        }
        public Task Enable()=>Repository.SetAccess(Company,true,User,default);
        public async Task Execute(string sql,params (string,object)[] values)
        {await using var c=new SqlConnection(Connection);await c.OpenAsync();await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@company",Company);cmd.Parameters.AddWithValue("@mailbox",Mailbox);cmd.Parameters.AddWithValue("@user",User);foreach(var (key,value) in values)cmd.Parameters.AddWithValue(key,value);await cmd.ExecuteNonQueryAsync();}
        public async Task<int> Number(string sql)
        {await using var c=new SqlConnection(Connection);await c.OpenAsync();await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@company",Company);return Convert.ToInt32(await cmd.ExecuteScalarAsync());}
        public async ValueTask DisposeAsync()=>await Execute("DELETE website_leads.delivery_attempts WHERE company_id=@company; DELETE website_leads.requests WHERE company_id=@company; DELETE website_leads.contacts WHERE company_id=@company; DELETE website_leads.resources WHERE company_id=@company; DELETE website_leads.site_keys WHERE company_id=@company; DELETE website_leads.sites WHERE company_id=@company; DELETE website_leads.company_access WHERE company_id=@company; DELETE auth.platform_audit_logs WHERE company_id=@company; DELETE app_config.mailpool_mailboxes WHERE company_id=@company; DELETE auth.companies WHERE id=@company;");
    }
    private sealed class WebsiteApplication(TenantContext? context=null):WebApplicationFactory<WebsiteResourceIntakeController>
    {
        protected override void ConfigureWebHost(IWebHostBuilder builder)
        {
            builder.UseEnvironment("Development");
            builder.UseSetting("ConnectionStrings:ECUSA",Connection);
            builder.UseSetting("Jwt:Key","website-intake-test-key-at-least-32-characters");
            builder.ConfigureTestServices(services=>
            {
                services.RemoveAll<IHostedService>();
                services.RemoveAll<SqlConnectionFactory>();
                services.AddSingleton(new SqlConnectionFactory(Connection));
                if(context is not null)
                {
                    services.RemoveAll<ITenantContextResolver>();services.AddSingleton<ITenantContextResolver>(new FixedTenant(context));
                    services.RemoveAll<IAuthSessionValidator>();services.AddSingleton<IAuthSessionValidator>(new ActiveSession());
                }
            });
        }
    }
    private sealed class FixedTenant(TenantContext context):ITenantContextResolver
    {
        public Task<TenantResolution> ResolveAsync(ClaimsPrincipal principal,Guid? company,CancellationToken token)=>Task.FromResult(TenantResolution.Success(context));
    }
    private sealed class ActiveSession:IAuthSessionValidator
    {
        public Task<bool> IsActiveAsync(Guid session,Guid user,CancellationToken token)=>Task.FromResult(true);
    }
}
