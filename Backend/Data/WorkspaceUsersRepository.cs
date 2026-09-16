using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public interface IUserDailyProspectLimitReader
{
    Task<int?> GetDailyProspectLimitAsync(Guid id, CancellationToken token);
}

public sealed class WorkspaceUsersRepository(SqlConnectionFactory factory) : IUserDailyProspectLimitReader
{
    public async Task<int?> GetDailyProspectLimitAsync(Guid id,CancellationToken token)
    { await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("SELECT daily_prospect_limit FROM auth.users WHERE id=@id AND is_active=1",c);Add(cmd,"@id",id);var value=await cmd.ExecuteScalarAsync(token);return value is null or DBNull?null:Convert.ToInt32(value); }

    public async Task<IReadOnlyList<WorkspaceUserResponse>> GetAllAsync(CancellationToken token)
    { await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("SELECT id,email,username,full_name,is_active,CASE WHEN locked_until>SYSUTCDATETIME() THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END,must_change_password,daily_prospect_limit,created_at,last_login_at FROM auth.users ORDER BY full_name,username",c);await using var r=await cmd.ExecuteReaderAsync(token);var raw=new List<(Guid,string,string,string,bool,bool,bool,int?,DateTimeOffset,DateTimeOffset?)>();while(await r.ReadAsync(token))raw.Add((r.GetGuid(0),r.GetString(1),r.GetString(2),r.GetString(3),r.GetBoolean(4),r.GetBoolean(5),r.GetBoolean(6),r.IsDBNull(7)?null:r.GetInt32(7),r.GetFieldValue<DateTimeOffset>(8),r.IsDBNull(9)?null:r.GetFieldValue<DateTimeOffset>(9)));await r.CloseAsync();var result=new List<WorkspaceUserResponse>();foreach(var u in raw)result.Add(new(u.Item1,u.Item2,u.Item3,u.Item4,await AuthRepository.ReadCodesAsync(c,u.Item1,true,token),await AuthRepository.ReadCodesAsync(c,u.Item1,false,token),u.Item5,u.Item6,u.Item7,u.Item8,u.Item9,u.Item10));return result; }

    public async Task<WorkspaceUserResponse> CreateAsync(CreateWorkspaceUserRequest request,string password,Guid assignedBy,CancellationToken token)
    { await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var tx=(SqlTransaction)await c.BeginTransactionAsync(token);var id=Guid.NewGuid();await using(var cmd=new SqlCommand("INSERT INTO auth.users(id,email,username,full_name,password_hash,is_active,must_change_password,daily_prospect_limit,password_changed_at,updated_at) VALUES(@id,LOWER(LTRIM(RTRIM(@email))),@username,@name,@hash,@active,1,@daily_limit,SYSUTCDATETIME(),SYSUTCDATETIME())",c,tx)){Add(cmd,"@id",id);Add(cmd,"@email",request.Email);Add(cmd,"@username",request.Username);Add(cmd,"@name",request.FullName);Add(cmd,"@hash",BCrypt.Net.BCrypt.HashPassword(password,12));Add(cmd,"@active",request.IsActive);Add(cmd,"@daily_limit",request.DailyProspectLimit);await cmd.ExecuteNonQueryAsync(token);}await ReplaceAsync(c,tx,id,request.Role,request.Modules,assignedBy,token);await tx.CommitAsync(token);return (await GetByIdAsync(id,token))!; }

    public async Task<WorkspaceUserResponse?> UpdateAsync(Guid id,UpdateWorkspaceUserRequest request,Guid assignedBy,CancellationToken token)
    { await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var tx=(SqlTransaction)await c.BeginTransactionAsync(token);await using(var cmd=new SqlCommand("UPDATE auth.users SET is_active=@active,daily_prospect_limit=@daily_limit,locked_until=CASE WHEN @active=1 THEN NULL ELSE locked_until END,failed_login_attempts=CASE WHEN @active=1 THEN 0 ELSE failed_login_attempts END,updated_at=SYSUTCDATETIME() WHERE id=@id",c,tx)){Add(cmd,"@active",request.IsActive);Add(cmd,"@daily_limit",request.DailyProspectLimit);Add(cmd,"@id",id);if(await cmd.ExecuteNonQueryAsync(token)==0){await tx.RollbackAsync(token);return null;}}await ReplaceAsync(c,tx,id,request.Role,request.Modules,assignedBy,token);await tx.CommitAsync(token);return await GetByIdAsync(id,token); }

    public async Task<bool> ResetPasswordAsync(Guid id,string password,CancellationToken token){await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("UPDATE auth.users SET password_hash=@hash,must_change_password=1,failed_login_attempts=0,locked_until=NULL,password_changed_at=SYSUTCDATETIME(),updated_at=SYSUTCDATETIME() WHERE id=@id",c);Add(cmd,"@hash",BCrypt.Net.BCrypt.HashPassword(password,12));Add(cmd,"@id",id);return await cmd.ExecuteNonQueryAsync(token)==1;}

    private async Task<WorkspaceUserResponse?> GetByIdAsync(Guid id,CancellationToken token){var all=await GetAllAsync(token);return all.SingleOrDefault(x=>x.Id==id);}
    private static async Task ReplaceAsync(SqlConnection c,SqlTransaction tx,Guid id,string role,string[] modules,Guid by,CancellationToken token){await using var roleCmd=new SqlCommand("DELETE FROM auth.user_roles WHERE user_id=@id; INSERT INTO auth.user_roles(user_id,role_id,assigned_by) SELECT @id,id,@by FROM auth.roles WHERE code=@role",c,tx);Add(roleCmd,"@id",id);Add(roleCmd,"@by",by);Add(roleCmd,"@role",role);await roleCmd.ExecuteNonQueryAsync(token);await using var del=new SqlCommand("DELETE FROM auth.user_modules WHERE user_id=@id",c,tx);Add(del,"@id",id);await del.ExecuteNonQueryAsync(token);foreach(var module in modules){await using var cmd=new SqlCommand("INSERT INTO auth.user_modules(user_id,module_code,assigned_by) SELECT @id,code,@by FROM auth.modules WHERE code=@module",c,tx);Add(cmd,"@id",id);Add(cmd,"@by",by);Add(cmd,"@module",module);await cmd.ExecuteNonQueryAsync(token);}}
    private static void Add(SqlCommand c,string n,object? v)=>c.Parameters.AddWithValue(n,v??DBNull.Value);
}
