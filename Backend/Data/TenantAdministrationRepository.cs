using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class TenantAdministrationRepository(SqlConnectionFactory factory)
{
  public async Task<IReadOnlyList<TenantCompanyOptionResponse>> GetAvailableCompaniesAsync(
      Guid userId, CancellationToken token)
  {
    const string sql = """
            DECLARE @isSuperAdmin bit=CASE WHEN EXISTS(
              SELECT 1 FROM auth.user_roles ur JOIN auth.roles r ON r.id=ur.role_id
              WHERE ur.user_id=@userId AND r.code='super_admin') THEN 1 ELSE 0 END;
            SELECT c.id,c.name,c.slug,CASE WHEN @isSuperAdmin=1 THEN NULL ELSE cm.role END
            FROM auth.companies c
            LEFT JOIN auth.company_memberships cm
              ON cm.company_id=c.id AND cm.user_id=@userId AND cm.status='active'
            WHERE c.status='active'
              AND EXISTS (SELECT 1 FROM auth.users u WHERE u.id=@userId AND u.is_active=1)
              AND (@isSuperAdmin=1 OR cm.user_id IS NOT NULL)
            ORDER BY c.name,c.id;
            """;
    await using var connection = factory.CreateConnection();
    await connection.OpenAsync(token);
    await using var command = new SqlCommand(sql, connection);
    command.Parameters.AddWithValue("@userId", userId);
    await using var reader = await command.ExecuteReaderAsync(token);
    var result = new List<TenantCompanyOptionResponse>();
    while (await reader.ReadAsync(token))
      result.Add(new(reader.GetGuid(0), reader.GetString(1), reader.GetString(2),
          reader.IsDBNull(3) ? null : reader.GetString(3)));
    return result;
  }

  public async Task<IReadOnlyList<CompanySummaryResponse>> GetCompaniesAsync(
      CancellationToken token)
  {
    const string sql = """
            SELECT c.id,c.name,c.slug,c.status,c.created_at,
                   COUNT(CASE WHEN cm.status='active' THEN 1 END)
            FROM auth.companies c
            LEFT JOIN auth.company_memberships cm ON cm.company_id=c.id
            GROUP BY c.id,c.name,c.slug,c.status,c.created_at
            ORDER BY c.name,c.id;
            """;
    await using var connection = factory.CreateConnection();
    await connection.OpenAsync(token);
    await using var command = new SqlCommand(sql, connection);
    await using var reader = await command.ExecuteReaderAsync(token);
    var result = new List<CompanySummaryResponse>();
    while (await reader.ReadAsync(token))
      result.Add(new(
          reader.GetGuid(0), reader.GetString(1), reader.GetString(2), reader.GetString(3),
          reader.GetInt32(5), reader.GetFieldValue<DateTimeOffset>(4)));
    return result;
  }

  public async Task<CompanySummaryResponse?> GetCompanyAsync(Guid id, CancellationToken token) =>
      (await GetCompaniesAsync(token)).SingleOrDefault(company => company.Id == id);

  public async Task<CompanySummaryResponse> CreateCompanyAsync(
      CreateCompanyRequest request,
      Guid actorUserId,
      CancellationToken token)
  {
    var id = Guid.NewGuid();
    const string sql = """
            INSERT auth.companies(id,name,slug,status,created_by)
            VALUES(@id,@name,@slug,'active',@actor);
            """;
    await using var connection = factory.CreateConnection();
    await connection.OpenAsync(token);
    await using var command = new SqlCommand(sql, connection);
    command.Parameters.AddWithValue("@id", id);
    command.Parameters.AddWithValue("@name", request.Name);
    command.Parameters.AddWithValue("@slug", request.Slug);
    command.Parameters.AddWithValue("@actor", actorUserId);
    await command.ExecuteNonQueryAsync(token);
    return (await GetCompanyAsync(id, token))!;
  }

  public async Task<CompanySummaryResponse?> UpdateCompanyAsync(
      Guid id,
      string status,
      CancellationToken token)
  {
    await using var connection = factory.CreateConnection();
    await connection.OpenAsync(token);
    await using var command = new SqlCommand(
        "UPDATE auth.companies SET status=@status,updated_at=SYSUTCDATETIME() WHERE id=@id",
        connection);
    command.Parameters.AddWithValue("@id", id);
    command.Parameters.AddWithValue("@status", status);
    return await command.ExecuteNonQueryAsync(token) == 0
        ? null
        : await GetCompanyAsync(id, token);
  }

  public async Task AuditContextEntryAsync(
      Guid companyId,
      Guid actorUserId,
      string? ipAddress,
      string? userAgent,
      CancellationToken token)
  {
    const string sql = """
            INSERT auth.tenant_context_audit(company_id,actor_user_id,action,ip_address,user_agent)
            VALUES(@company,@actor,'context_entered',@ip,@agent);
            """;
    await using var connection = factory.CreateConnection();
    await connection.OpenAsync(token);
    await using var command = new SqlCommand(sql, connection);
    command.Parameters.AddWithValue("@company", companyId);
    command.Parameters.AddWithValue("@actor", actorUserId);
    command.Parameters.AddWithValue("@ip", (object?)ipAddress ?? DBNull.Value);
    command.Parameters.AddWithValue("@agent", (object?)userAgent ?? DBNull.Value);
    await command.ExecuteNonQueryAsync(token);
  }
}
