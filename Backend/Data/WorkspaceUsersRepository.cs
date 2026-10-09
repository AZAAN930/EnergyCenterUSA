using Backend.Contracts;
using Microsoft.Data.SqlClient;
using Backend.Security;

namespace Backend.Data;

public interface IUserDailyProspectLimitReader
{
    Task<int?> GetDailyProspectLimitAsync(Guid id, CancellationToken token);
}

public sealed class WorkspaceUsersRepository(SqlConnectionFactory factory, ITenantContextAccessor tenantAccessor) : IUserDailyProspectLimitReader
{
    public async Task<int?> GetDailyProspectLimitAsync(Guid id,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();
        const string sql="""
            SELECT CASE
                WHEN u.daily_prospect_limit IS NULL THEN company.daily_lead_limit
                WHEN u.daily_prospect_limit < company.daily_lead_limit THEN u.daily_prospect_limit
                ELSE company.daily_lead_limit
            END
            FROM auth.users u
            JOIN auth.company_memberships membership
              ON membership.user_id=u.id
             AND membership.company_id=@companyId
             AND membership.status='active'
            JOIN auth.companies company
              ON company.id=membership.company_id
             AND company.status='active'
            WHERE u.id=@id AND u.is_active=1;
            """;
        await using var c=factory.CreateConnection();
        await c.OpenAsync(token);
        await using var cmd=new SqlCommand(sql,c);
        Add(cmd,"@companyId",tenant.CompanyId);
        Add(cmd,"@id",id);
        var value=await cmd.ExecuteScalarAsync(token);
        return value is null or DBNull?null:Convert.ToInt32(value);
    }

    public async Task<IReadOnlyList<WorkspaceUserResponse>> GetAllAsync(CancellationToken token)
    { var tenant=tenantAccessor.RequireCurrent();await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("SELECT u.id,u.email,u.username,u.full_name,u.is_active,CASE WHEN u.locked_until>SYSUTCDATETIME() THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END,u.must_change_password,u.daily_prospect_limit,u.created_at,u.last_login_at,cm.role FROM auth.users u JOIN auth.company_memberships cm ON cm.user_id=u.id WHERE cm.company_id=@companyId ORDER BY u.full_name,u.username",c);Add(cmd,"@companyId",tenant.CompanyId);await using var r=await cmd.ExecuteReaderAsync(token);var raw=new List<(Guid,string,string,string,bool,bool,bool,int?,DateTimeOffset,DateTimeOffset?,string)>();while(await r.ReadAsync(token))raw.Add((r.GetGuid(0),r.GetString(1),r.GetString(2),r.GetString(3),r.GetBoolean(4),r.GetBoolean(5),r.GetBoolean(6),r.IsDBNull(7)?null:r.GetInt32(7),r.GetFieldValue<DateTimeOffset>(8),r.IsDBNull(9)?null:r.GetFieldValue<DateTimeOffset>(9),r.GetString(10)));await r.CloseAsync();var result=new List<WorkspaceUserResponse>();foreach(var u in raw)result.Add(new(u.Item1,u.Item2,u.Item3,u.Item4,[u.Item11],await AuthRepository.ReadCodesAsync(c,u.Item1,false,token),u.Item5,u.Item6,u.Item7,u.Item8,u.Item9,u.Item10));return result; }

    public async Task<WorkspaceUserResponse> CreateAsync(CreateWorkspaceUserRequest request,string password,Guid assignedBy,CancellationToken token)
    { var tenant=tenantAccessor.RequireCurrent();await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var tx=(SqlTransaction)await c.BeginTransactionAsync(token);var id=Guid.NewGuid();await using(var cmd=new SqlCommand("INSERT INTO auth.users(id,email,username,full_name,password_hash,is_active,must_change_password,daily_prospect_limit,password_changed_at,updated_at) VALUES(@id,LOWER(LTRIM(RTRIM(@email))),@username,@name,@hash,@active,1,@daily_limit,SYSUTCDATETIME(),SYSUTCDATETIME())",c,tx)){Add(cmd,"@id",id);Add(cmd,"@email",request.Email);Add(cmd,"@username",request.Username);Add(cmd,"@name",request.FullName);Add(cmd,"@hash",BCrypt.Net.BCrypt.HashPassword(password,12));Add(cmd,"@active",request.IsActive);Add(cmd,"@daily_limit",request.DailyProspectLimit);await cmd.ExecuteNonQueryAsync(token);}await ReplaceAsync(c,tx,id,request.Role,request.Modules,assignedBy,tenant.CompanyId,token);await tx.CommitAsync(token);return (await GetByIdAsync(id,token))!; }

    public async Task<WorkspaceUserResponse?> UpdateAsync(Guid id,UpdateWorkspaceUserRequest request,Guid assignedBy,CancellationToken token)
    { var tenant=tenantAccessor.RequireCurrent();await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var tx=(SqlTransaction)await c.BeginTransactionAsync(token);await using(var cmd=new SqlCommand("UPDATE u SET is_active=@active,daily_prospect_limit=@daily_limit,locked_until=CASE WHEN @active=1 THEN NULL ELSE locked_until END,failed_login_attempts=CASE WHEN @active=1 THEN 0 ELSE failed_login_attempts END,updated_at=SYSUTCDATETIME() FROM auth.users u JOIN auth.company_memberships cm ON cm.user_id=u.id AND cm.company_id=@companyId WHERE u.id=@id",c,tx)){Add(cmd,"@companyId",tenant.CompanyId);Add(cmd,"@active",request.IsActive);Add(cmd,"@daily_limit",request.DailyProspectLimit);Add(cmd,"@id",id);if(await cmd.ExecuteNonQueryAsync(token)==0){await tx.RollbackAsync(token);return null;}}await ReplaceAsync(c,tx,id,request.Role,request.Modules,assignedBy,tenant.CompanyId,token);await tx.CommitAsync(token);return await GetByIdAsync(id,token); }

    public async Task<bool> ResetPasswordAsync(Guid id,string password,CancellationToken token){var tenant=tenantAccessor.RequireCurrent();await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("UPDATE u SET password_hash=@hash,must_change_password=1,failed_login_attempts=0,locked_until=NULL,password_changed_at=SYSUTCDATETIME(),updated_at=SYSUTCDATETIME() FROM auth.users u JOIN auth.company_memberships cm ON cm.user_id=u.id AND cm.company_id=@companyId WHERE u.id=@id",c);Add(cmd,"@companyId",tenant.CompanyId);Add(cmd,"@hash",BCrypt.Net.BCrypt.HashPassword(password,12));Add(cmd,"@id",id);return await cmd.ExecuteNonQueryAsync(token)==1;}

    private async Task<WorkspaceUserResponse?> GetByIdAsync(Guid id,CancellationToken token){var all=await GetAllAsync(token);return all.SingleOrDefault(x=>x.Id==id);}
    private static async Task ReplaceAsync(SqlConnection c,SqlTransaction tx,Guid id,string role,string[] modules,Guid by,Guid companyId,CancellationToken token){var membershipRole=role switch{"admin"=>"company_admin","super_admin"=>"company_admin",_=>role};await using var membership=new SqlCommand("MERGE auth.company_memberships AS target USING (SELECT @companyId company_id,@id user_id) source ON target.company_id=source.company_id AND target.user_id=source.user_id WHEN MATCHED THEN UPDATE SET role=@membershipRole,status='active',updated_at=SYSUTCDATETIME() WHEN NOT MATCHED THEN INSERT(company_id,user_id,role,status,created_by) VALUES(@companyId,@id,@membershipRole,'active',@by);",c,tx);Add(membership,"@companyId",companyId);Add(membership,"@id",id);Add(membership,"@membershipRole",membershipRole);Add(membership,"@by",by);await membership.ExecuteNonQueryAsync(token);await using var roleCmd=new SqlCommand("DELETE FROM auth.user_roles WHERE user_id=@id; INSERT INTO auth.user_roles(user_id,role_id,assigned_by) SELECT @id,id,@by FROM auth.roles WHERE code=@role",c,tx);Add(roleCmd,"@id",id);Add(roleCmd,"@by",by);Add(roleCmd,"@role",role);await roleCmd.ExecuteNonQueryAsync(token);await using var del=new SqlCommand("DELETE FROM auth.user_modules WHERE user_id=@id",c,tx);Add(del,"@id",id);await del.ExecuteNonQueryAsync(token);foreach(var module in modules){await using var cmd=new SqlCommand("INSERT INTO auth.user_modules(user_id,module_code,assigned_by) SELECT @id,code,@by FROM auth.modules WHERE code=@module",c,tx);Add(cmd,"@id",id);Add(cmd,"@by",by);Add(cmd,"@module",module);await cmd.ExecuteNonQueryAsync(token);}}
    private static void Add(SqlCommand c,string n,object? v)=>c.Parameters.AddWithValue(n,v??DBNull.Value);
}
