using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class BackgroundServicesRepository(SqlConnectionFactory factory)
{
    public const string ScraperCode = "scraper";
    public const string SendEmailCode = "send_email";

    public async Task<BackgroundServicesConfigurationResponse> GetConfigurationAsync(
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT code, name, webhook_url, updated_at
            FROM app_config.background_services
            WHERE code IN ('scraper', 'send_email')
            ORDER BY code;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        var services = new Dictionary<string, BackgroundServiceResponse>(StringComparer.Ordinal);
        while (await reader.ReadAsync(cancellationToken))
        {
            var service = new BackgroundServiceResponse(
                reader.GetString(0),
                reader.GetString(1),
                reader.GetString(2),
                reader.GetFieldValue<DateTimeOffset>(3));
            services[service.Code] = service;
        }

        if (!services.TryGetValue(ScraperCode, out var scraper)
            || !services.TryGetValue(SendEmailCode, out var sendEmail))
            throw new InvalidOperationException(
                "Background services are not configured. Apply database migration 004_background_services.sql.");

        return new BackgroundServicesConfigurationResponse(scraper, sendEmail);
    }

    public async Task<string?> GetWebhookUrlAsync(
        string code,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT webhook_url
            FROM app_config.background_services
            WHERE code = @code;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@code", code);
        return (string?)await command.ExecuteScalarAsync(cancellationToken);
    }

    public async Task<BackgroundServicesConfigurationResponse> UpdateAsync(
        UpdateBackgroundServicesRequest request,
        Guid updatedBy,
        CancellationToken cancellationToken)
    {
        const string sql = """
            UPDATE app_config.background_services SET webhook_url=@scraper_url,updated_at=SYSUTCDATETIME(),updated_by=@updated_by WHERE code='scraper';
            UPDATE app_config.background_services SET webhook_url=@send_email_url,updated_at=SYSUTCDATETIME(),updated_by=@updated_by WHERE code='send_email';
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@scraper_url", request.ScraperWebhookUrl);
        command.Parameters.AddWithValue("@send_email_url", request.SendEmailWebhookUrl);
        command.Parameters.AddWithValue("@updated_by", updatedBy);
        await command.ExecuteNonQueryAsync(cancellationToken);
        return await GetConfigurationAsync(cancellationToken);
    }
}
