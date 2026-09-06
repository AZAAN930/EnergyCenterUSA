using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class DndEmailsRepository(SqlConnectionFactory factory)
{
    public async Task<bool> IsSuppressedAsync(string email,CancellationToken token){await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("SELECT CASE WHEN EXISTS(SELECT 1 FROM lead_management.unsubscribe_emails WHERE email=LOWER(LTRIM(RTRIM(@email))) AND resubscribed_at IS NULL) THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END",c);cmd.Parameters.AddWithValue("@email",email);return (bool)(await cmd.ExecuteScalarAsync(token)??false);}
    public async Task<IReadOnlyList<DndEmailResponse>> GetAllAsync(CancellationToken token)
    {
        const string sql="""
        SELECT u.id,u.email,u.prospect_id,p.display_id,p.name,u.source,u.reason,u.unsubscribed_at
        FROM lead_management.unsubscribe_emails u
        LEFT JOIN lead_management.prospects p ON p.id=u.prospect_id
        WHERE u.resubscribed_at IS NULL ORDER BY u.unsubscribed_at DESC,u.id DESC;
        """;
        await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);await using var r=await cmd.ExecuteReaderAsync(token);var rows=new List<DndEmailResponse>();
        while(await r.ReadAsync(token)) rows.Add(new(r.GetInt64(0),r.GetString(1),r.IsDBNull(2)?null:r.GetInt64(2),r.IsDBNull(3)?null:r.GetString(3),r.IsDBNull(4)?null:r.GetString(4),r.GetString(5),r.IsDBNull(6)?null:r.GetString(6),r.GetFieldValue<DateTimeOffset>(7)));
        return rows;
    }
}
