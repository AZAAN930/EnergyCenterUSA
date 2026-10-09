using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class ControlHubRepository(SqlConnectionFactory factory)
{
  public async Task<ControlHubDashboardResponse> DashboardAsync(CancellationToken token)
  {
    const string sql="""
      SELECT c.id,c.name,c.slug,c.status,c.plan_code,
        (SELECT COUNT(*) FROM auth.company_memberships x WHERE x.company_id=c.id AND x.status='active'),
        (SELECT COUNT(*) FROM app_config.mailpool_mailboxes x WHERE x.company_id=c.id AND x.status<>'disabled'),
        (SELECT COUNT(*) FROM lead_management.campaign_messages x WHERE x.company_id=c.id AND x.status='sent' AND x.sent_at>=CONVERT(date,SYSUTCDATETIME())),
        c.daily_email_limit,
        (SELECT COUNT(*) FROM lead_management.prospects x WHERE x.company_id=c.id AND x.created_at>=CONVERT(date,SYSUTCDATETIME())),
        c.daily_lead_limit,c.dashboard_theme
      FROM auth.companies c ORDER BY c.name;
      SELECT u.id,u.full_name,u.email,c.name,cm.role,cm.status,u.last_login_at
      FROM auth.company_memberships cm JOIN auth.users u ON u.id=cm.user_id JOIN auth.companies c ON c.id=cm.company_id ORDER BY c.name,u.full_name;
      SELECT m.id,m.email_address,c.name,m.provider,m.status,
        (SELECT COUNT(*) FROM lead_management.campaign_messages msg JOIN lead_management.campaigns cp ON cp.company_id=msg.company_id AND cp.id=msg.campaign_id WHERE cp.mailbox_id=m.id AND msg.status='sent' AND msg.sent_at>=CONVERT(date,SYSUTCDATETIME())),
        m.daily_sending_limit,m.tested_at FROM app_config.mailpool_mailboxes m JOIN auth.companies c ON c.id=m.company_id ORDER BY c.name,m.email_address;
      SELECT TOP(1) CONVERT(varchar(10),s.id),N'Platform default',s.discovery_provider,s.intent_provider,COALESCE(s.primary_model,N''),
        CONVERT(bit,CASE WHEN NULLIF(s.google_places_api_key,N'') IS NULL THEN 0 ELSE 1 END),
        CONVERT(bit,CASE WHEN NULLIF(s.primary_api_key,N'') IS NULL THEN 0 ELSE 1 END),s.updated_at
      FROM app_config.scraper_configuration s;
      SELECT TOP(100) a.id,a.created_at,c.name,a.actor,a.event_type,COALESCE(a.prospect_name,a.message),
        CASE WHEN a.event_type LIKE '%fail%' OR a.event_type LIKE '%error%' THEN 'critical' ELSE 'info' END
      FROM lead_management.activity_logs a JOIN auth.companies c ON c.id=a.company_id ORDER BY a.created_at DESC,a.id DESC;
      """;
    await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c); await using var r=await cmd.ExecuteReaderAsync(token);
    var agencies=new List<ControlHubAgencyResponse>(); while(await r.ReadAsync(token)){var status=r.GetString(3);agencies.Add(new(r.GetGuid(0),r.GetString(1),r.GetString(2),status,Title(r.GetString(4)),r.GetInt32(5),r.GetInt32(6),r.GetInt32(7),r.GetInt32(8),r.GetInt32(9),r.GetInt32(10),status=="active"?"healthy":"critical",Title(r.GetString(11))));}
    await r.NextResultAsync(token); var users=new List<ControlHubUserResponse>(); while(await r.ReadAsync(token))users.Add(new(r.GetGuid(0),r.GetString(1),r.GetString(2),r.GetString(3),r.GetString(4)=="company_admin"?"Admin":"User",Title(r.GetString(5)),r.IsDBNull(6)?null:r.GetFieldValue<DateTimeOffset>(6)));
    await r.NextResultAsync(token); var mailboxes=new List<ControlHubMailboxResponse>(); while(await r.ReadAsync(token)){var status=r.GetString(4);mailboxes.Add(new(r.GetGuid(0),r.GetString(1),r.GetString(2),Title(r.GetString(3)),status=="connected"?"healthy":status=="error"?"critical":"warning",r.GetInt32(5),r.GetInt32(6),r.IsDBNull(7)?null:r.GetFieldValue<DateTimeOffset>(7)));}
    await r.NextResultAsync(token); var providers=new List<ControlHubProviderResponse>(); while(await r.ReadAsync(token)){var google=r.GetBoolean(5);var ai=r.GetBoolean(6);providers.Add(new(r.GetString(0),r.GetString(1),Title(r.GetString(2)),Title(r.GetString(3)),r.GetString(4),google,ai,r.GetFieldValue<DateTimeOffset>(7),google&&ai?"healthy":"warning"));}
    await r.NextResultAsync(token); var activity=new List<ControlHubActivityResponse>(); while(await r.ReadAsync(token))activity.Add(new(r.GetInt64(0),r.GetFieldValue<DateTimeOffset>(1),r.GetString(2),r.GetString(3),r.GetString(4),r.GetString(5),r.GetString(6)));
    return new(agencies,users,mailboxes,providers,activity);
  }

  public async Task CreateCompanyAsync(CreateControlHubCompanyRequest request,Guid actor,CancellationToken token)
  { const string sql="INSERT auth.companies(name,slug,status,created_by,plan_code,daily_email_limit,daily_lead_limit) VALUES(@name,@slug,'active',@actor,@plan,@email,@lead)"; await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@name",request.Name);cmd.Parameters.AddWithValue("@slug",request.Slug!);cmd.Parameters.AddWithValue("@actor",actor);cmd.Parameters.AddWithValue("@plan",request.Plan.ToLowerInvariant());cmd.Parameters.AddWithValue("@email",request.EmailLimit);cmd.Parameters.AddWithValue("@lead",request.LeadLimit);await cmd.ExecuteNonQueryAsync(token); }
  public async Task<bool> UpdateCompanyAsync(Guid id,UpdateControlHubCompanyRequest request,CancellationToken token)
  { const string sql="UPDATE auth.companies SET name=@name,slug=@slug,status=@status,plan_code=@plan,daily_email_limit=@email,daily_lead_limit=@lead,updated_at=SYSUTCDATETIME() WHERE id=@id";await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@id",id);cmd.Parameters.AddWithValue("@name",request.Name);cmd.Parameters.AddWithValue("@slug",request.Slug);cmd.Parameters.AddWithValue("@status",request.Status);cmd.Parameters.AddWithValue("@plan",request.Plan.ToLowerInvariant());cmd.Parameters.AddWithValue("@email",request.EmailLimit);cmd.Parameters.AddWithValue("@lead",request.LeadLimit);return await cmd.ExecuteNonQueryAsync(token)==1;}
  public async Task<bool> ArchiveCompanyAsync(Guid id,CancellationToken token)
  {await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("UPDATE auth.companies SET status='deactivated',updated_at=SYSUTCDATETIME() WHERE id=@id",c);cmd.Parameters.AddWithValue("@id",id);return await cmd.ExecuteNonQueryAsync(token)==1;}
  private static string Title(string value)=>string.Join(' ',value.Split('_','-',StringSplitOptions.RemoveEmptyEntries).Select(x=>char.ToUpperInvariant(x[0])+x[1..]));
}
