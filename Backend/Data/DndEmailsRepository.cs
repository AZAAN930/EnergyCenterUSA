using Backend.Contracts;
using Microsoft.Data.SqlClient;
using Backend.Security;

namespace Backend.Data;

public sealed class DndEmailsRepository(SqlConnectionFactory factory, ITenantContextAccessor tenantAccessor)
{
    public async Task<bool> IsSuppressedAsync(string email,CancellationToken token){var tenant=tenantAccessor.RequireCurrent();await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("SELECT CASE WHEN EXISTS(SELECT 1 FROM lead_management.unsubscribe_emails WHERE company_id=@companyId AND email=LOWER(LTRIM(RTRIM(@email))) AND resubscribed_at IS NULL) THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END",c);cmd.Parameters.AddWithValue("@companyId",tenant.CompanyId);cmd.Parameters.AddWithValue("@email",email);return (bool)(await cmd.ExecuteScalarAsync(token)??false);}
    public async Task<IReadOnlyList<DndEmailResponse>> GetAllAsync(CancellationToken token)
    {
        const string sql="""
        SELECT u.id,u.email,u.prospect_id,p.display_id,p.name,u.source,u.reason,u.feedback_code,u.feedback_text,u.feedback_at,u.unsubscribed_at
        FROM lead_management.unsubscribe_emails u
        LEFT JOIN lead_management.prospects p ON p.company_id=u.company_id AND p.id=u.prospect_id
        WHERE u.company_id=@companyId AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId) AND u.resubscribed_at IS NULL ORDER BY u.unsubscribed_at DESC,u.id DESC;
        """;
        var tenant=tenantAccessor.RequireCurrent();await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@companyId",tenant.CompanyId);cmd.Parameters.AddWithValue("@ownerUserId",(object?)tenant.OwnerUserIdFilter??DBNull.Value);await using var r=await cmd.ExecuteReaderAsync(token);var rows=new List<DndEmailResponse>();
        while(await r.ReadAsync(token)) rows.Add(new(r.GetInt64(0),r.GetString(1),r.IsDBNull(2)?null:r.GetInt64(2),r.IsDBNull(3)?null:r.GetString(3),r.IsDBNull(4)?null:r.GetString(4),r.GetString(5),r.IsDBNull(6)?null:r.GetString(6),r.IsDBNull(7)?null:r.GetString(7),r.IsDBNull(8)?null:r.GetString(8),r.IsDBNull(9)?null:r.GetFieldValue<DateTimeOffset>(9),r.GetFieldValue<DateTimeOffset>(10)));
        return rows;
    }
}
