using Backend.Contracts;
using Backend.Security;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed record AgencySettingsResponse(string Name, string? LogoDataUrl, string Theme);

public sealed class AgencySettingsRepository(SqlConnectionFactory factory, ITenantContextAccessor tenantAccessor)
{
    public async Task<AgencySettingsResponse> UpdateAsync(string name, string? logoDataUrl, string theme, CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand("UPDATE auth.companies SET name=@name,logo_data_url=@logo,dashboard_theme=@theme,updated_at=SYSUTCDATETIME() WHERE id=@id", connection);
        command.Parameters.AddWithValue("@name", name);
        command.Parameters.AddWithValue("@logo", (object?)logoDataUrl ?? DBNull.Value);
        command.Parameters.AddWithValue("@theme", theme);
        command.Parameters.AddWithValue("@id", tenant.CompanyId);
        await command.ExecuteNonQueryAsync(token);
        return new(name, logoDataUrl, theme);
    }
}
