using Microsoft.Data.SqlClient;

namespace Backend.Data;

internal sealed record TenantIdentityAccess(bool IsActive, bool IsSuperAdmin);
internal sealed record TenantCompanyAccess(
    Guid Id,
    string Name,
    string Slug,
    bool IsActive,
    string? MembershipRole,
    string? MembershipStatus,
    string? LogoDataUrl = null,
    string Theme = "emerald");

internal interface ITenantAccessReader
{
    Task<TenantIdentityAccess?> GetIdentityAsync(Guid userId, CancellationToken cancellationToken);
    Task<IReadOnlyList<TenantCompanyAccess>> GetCompaniesAsync(
        Guid userId,
        bool isSuperAdmin,
        Guid? selectedCompanyId,
        CancellationToken cancellationToken);
    Task<IReadOnlyList<string>> GetPermissionsAsync(
        string? companyRole,
        bool isSuperAdmin,
        CancellationToken cancellationToken);
}

internal sealed class TenantAccessRepository(SqlConnectionFactory factory) : ITenantAccessReader
{
    public async Task<TenantIdentityAccess?> GetIdentityAsync(
        Guid userId,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT u.is_active,
                   CONVERT(bit, CASE WHEN EXISTS (
                       SELECT 1 FROM auth.user_roles ur
                       INNER JOIN auth.roles r ON r.id=ur.role_id
                       WHERE ur.user_id=u.id AND r.code='super_admin'
                   ) THEN 1 ELSE 0 END)
            FROM auth.users u
            WHERE u.id=@user_id;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@user_id", userId);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        return await reader.ReadAsync(cancellationToken)
            ? new(reader.GetBoolean(0), reader.GetBoolean(1))
            : null;
    }

    public async Task<IReadOnlyList<TenantCompanyAccess>> GetCompaniesAsync(
        Guid userId,
        bool isSuperAdmin,
        Guid? selectedCompanyId,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT TOP (2) c.id,c.name,c.slug,c.logo_data_url,c.dashboard_theme,c.status,cm.role,cm.status
            FROM auth.companies c
            LEFT JOIN auth.company_memberships cm
              ON cm.company_id=c.id AND cm.user_id=@user_id
            WHERE
                (@company_id IS NOT NULL
                 AND c.id=@company_id
                 AND (@is_super_admin=1 OR cm.user_id IS NOT NULL))
                OR
                (@company_id IS NULL
                 AND c.status='active'
                 AND (@is_super_admin=1 OR cm.status='active'))
            ORDER BY c.created_at,c.id;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@user_id", userId);
        command.Parameters.AddWithValue("@is_super_admin", isSuperAdmin);
        command.Parameters.AddWithValue("@company_id", (object?)selectedCompanyId ?? DBNull.Value);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        var result = new List<TenantCompanyAccess>(2);
        while (await reader.ReadAsync(cancellationToken))
        {
            result.Add(new(
                reader.GetGuid(0),
                reader.GetString(1),
                reader.GetString(2),
                string.Equals(reader.GetString(5), "active", StringComparison.Ordinal),
                reader.IsDBNull(6) ? null : reader.GetString(6),
                reader.IsDBNull(7) ? null : reader.GetString(7),
                reader.IsDBNull(3) ? null : reader.GetString(3),
                reader.GetString(4)));
        }
        return result;
    }

    public async Task<IReadOnlyList<string>> GetPermissionsAsync(
        string? companyRole,
        bool isSuperAdmin,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT p.code
            FROM auth.permissions p
            WHERE @is_super_admin=1 OR EXISTS (
                SELECT 1 FROM auth.role_permissions rp
                WHERE rp.permission_code=p.code AND rp.role=@role
            )
            ORDER BY p.code;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@is_super_admin", isSuperAdmin);
        command.Parameters.AddWithValue("@role", (object?)companyRole ?? DBNull.Value);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        var result = new List<string>();
        while (await reader.ReadAsync(cancellationToken)) result.Add(reader.GetString(0));
        return result;
    }
}

