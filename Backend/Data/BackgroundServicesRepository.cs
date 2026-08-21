using Backend.Contracts;
using Npgsql;
using NpgsqlTypes;

namespace Backend.Data;

public sealed class BackgroundServicesRepository(NpgsqlDataSource dataSource)
{
    public const string ScraperCode = "scraper";
    public const string SendEmailCode = "send_email";

    public async Task<BackgroundServicesConfigurationResponse> GetConfigurationAsync(
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT code, name, webhook_url, updated_at
            FROM app_config.background_services
            WHERE code = ANY(@codes)
            ORDER BY code;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue(
            "codes",
            NpgsqlDbType.Array | NpgsqlDbType.Varchar,
            new[] { ScraperCode, SendEmailCode });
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

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("code", NpgsqlDbType.Varchar, code);
        return (string?)await command.ExecuteScalarAsync(cancellationToken);
    }

    public async Task<BackgroundServicesConfigurationResponse> UpdateAsync(
        UpdateBackgroundServicesRequest request,
        Guid updatedBy,
        CancellationToken cancellationToken)
    {
        const string sql = """
            INSERT INTO app_config.background_services (
                code, name, webhook_url, updated_at, updated_by)
            VALUES
                ('scraper', 'Scraper Service', @scraper_url, now(), @updated_by),
                ('send_email', 'Send Email Service', @send_email_url, now(), @updated_by)
            ON CONFLICT (code) DO UPDATE
            SET webhook_url = EXCLUDED.webhook_url,
                updated_at = EXCLUDED.updated_at,
                updated_by = EXCLUDED.updated_by;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("scraper_url", NpgsqlDbType.Text, request.ScraperWebhookUrl);
        command.Parameters.AddWithValue("send_email_url", NpgsqlDbType.Text, request.SendEmailWebhookUrl);
        command.Parameters.AddWithValue("updated_by", updatedBy);
        await command.ExecuteNonQueryAsync(cancellationToken);
        return await GetConfigurationAsync(cancellationToken);
    }
}
