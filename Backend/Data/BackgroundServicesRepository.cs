using Backend.Contracts;
using Microsoft.Data.SqlClient;
using Backend.Security;

namespace Backend.Data;

public sealed class BackgroundServicesRepository(SqlConnectionFactory factory, ITenantContextAccessor tenantAccessor)
{
    public const string ScraperCode = "scraper";
    public const string SendEmailCode = "send_email";

    public async Task<BackgroundServicesConfigurationResponse> GetConfigurationAsync(
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT code, name, webhook_url, updated_at
            FROM app_config.background_services
            WHERE company_id=@companyId AND code IN ('scraper', 'send_email')
            ORDER BY code;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddCompany(command);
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
        await reader.CloseAsync();

        if (!services.TryGetValue(ScraperCode, out var scraper)
            || !services.TryGetValue(SendEmailCode, out var sendEmail))
            throw new InvalidOperationException(
                "Background services are not configured. Apply database migration 004_background_services.sql.");

        const string configSql = "SELECT discovery_provider,google_places_base_url,google_places_api_key,serper_base_url,serper_api_key,intent_provider,primary_model,primary_api_key,fallback_provider,fallback_model,fallback_api_key,updated_at,ollama_base_url,groq_base_url,gemini_base_url FROM app_config.scraper_configuration WHERE id=1";
        await using var configCommand = new SqlCommand(configSql, connection);
        await using var configReader = await configCommand.ExecuteReaderAsync(cancellationToken);
        if (!await configReader.ReadAsync(cancellationToken)) throw new InvalidOperationException("Scraper configuration is unavailable. Apply migration 008.");
        string? ProviderUrl(string? provider) => provider switch { "ollama" => configReader.IsDBNull(12)?null:configReader.GetString(12), "groq" => configReader.IsDBNull(13)?null:configReader.GetString(13), "gemini" => configReader.IsDBNull(14)?null:configReader.GetString(14), _ => null };
        var primary=configReader.GetString(5); var fallback=configReader.IsDBNull(8)?null:NormalizeOptional(configReader.GetString(8));
        var config = new ScraperConfigurationResponse(configReader.GetString(0),configReader.IsDBNull(1)?null:configReader.GetString(1),!configReader.IsDBNull(2),configReader.IsDBNull(3)?null:configReader.GetString(3),!configReader.IsDBNull(4),primary,ProviderUrl(primary),configReader.IsDBNull(6)?null:configReader.GetString(6),!configReader.IsDBNull(7),fallback,ProviderUrl(fallback),configReader.IsDBNull(9)?null:configReader.GetString(9),!configReader.IsDBNull(10),configReader.GetFieldValue<DateTimeOffset>(11));
        return new BackgroundServicesConfigurationResponse(scraper, sendEmail, config);
    }

    public async Task<string?> GetWebhookUrlAsync(
        string code,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT webhook_url
            FROM app_config.background_services
            WHERE company_id=@companyId AND code = @code;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddCompany(command);
        command.Parameters.AddWithValue("@code", code);
        return (string?)await command.ExecuteScalarAsync(cancellationToken);
    }

    public async Task<BackgroundServicesConfigurationResponse> UpdateAsync(
        UpdateBackgroundServicesRequest request,
        Guid updatedBy,
        CancellationToken cancellationToken)
    {
        var fallbackProvider = NormalizeOptional(request.FallbackProvider);
        var fallbackModel = fallbackProvider is null ? null : NormalizeOptional(request.FallbackModel);
        const string sql = """
            UPDATE app_config.background_services SET webhook_url=@scraper_url,updated_at=SYSUTCDATETIME(),updated_by=@updated_by WHERE company_id=@companyId AND code='scraper';
            UPDATE app_config.background_services SET webhook_url=@send_email_url,updated_at=SYSUTCDATETIME(),updated_by=@updated_by WHERE company_id=@companyId AND code='send_email';
            UPDATE app_config.scraper_configuration SET discovery_provider=@discovery,intent_provider=@intent,primary_model=@primary_model,fallback_provider=@fallback_provider,fallback_model=@fallback_model,
              google_places_base_url=NULLIF(@google_url,''),serper_base_url=NULLIF(@serper_url,''),
              ollama_base_url=CASE WHEN @intent='ollama' THEN NULLIF(@primary_url,'') WHEN @fallback_provider='ollama' THEN NULLIF(@fallback_url,'') ELSE ollama_base_url END,
              groq_base_url=CASE WHEN @intent='groq' THEN NULLIF(@primary_url,'') WHEN @fallback_provider='groq' THEN NULLIF(@fallback_url,'') ELSE groq_base_url END,
              gemini_base_url=CASE WHEN @intent='gemini' THEN NULLIF(@primary_url,'') WHEN @fallback_provider='gemini' THEN NULLIF(@fallback_url,'') ELSE gemini_base_url END,
              google_places_api_key=COALESCE(NULLIF(@google_key,''),google_places_api_key),serper_api_key=COALESCE(NULLIF(@serper_key,''),serper_api_key),primary_api_key=COALESCE(NULLIF(@primary_key,''),primary_api_key),fallback_api_key=COALESCE(NULLIF(@fallback_key,''),fallback_api_key),updated_at=SYSUTCDATETIME(),updated_by=@updated_by WHERE id=1;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddCompany(command);
        command.Parameters.AddWithValue("@scraper_url", request.ScraperWebhookUrl);
        command.Parameters.AddWithValue("@send_email_url", request.SendEmailWebhookUrl);
        command.Parameters.AddWithValue("@updated_by", updatedBy);
        command.Parameters.AddWithValue("@discovery", request.DiscoveryProvider);
        command.Parameters.AddWithValue("@intent", request.IntentProvider);
        command.Parameters.AddWithValue("@primary_model", (object?)request.PrimaryModel ?? DBNull.Value);
        command.Parameters.AddWithValue("@fallback_provider", (object?)fallbackProvider ?? DBNull.Value);
        command.Parameters.AddWithValue("@fallback_model", (object?)fallbackModel ?? DBNull.Value);
        command.Parameters.AddWithValue("@google_key", request.GooglePlacesApiKey ?? "");
        command.Parameters.AddWithValue("@google_url", request.GooglePlacesBaseUrl ?? "");
        command.Parameters.AddWithValue("@serper_url", request.SerperBaseUrl ?? "");
        command.Parameters.AddWithValue("@primary_url", request.PrimaryBaseUrl ?? "");
        command.Parameters.AddWithValue("@fallback_url", request.FallbackBaseUrl ?? "");
        command.Parameters.AddWithValue("@serper_key", request.SerperApiKey ?? "");
        command.Parameters.AddWithValue("@primary_key", request.PrimaryApiKey ?? "");
        command.Parameters.AddWithValue("@fallback_key", request.FallbackApiKey ?? "");
        await command.ExecuteNonQueryAsync(cancellationToken);
        return await GetConfigurationAsync(cancellationToken);
    }

    private void AddCompany(SqlCommand command) =>
        command.Parameters.AddWithValue("@companyId",tenantAccessor.RequireCurrent().CompanyId);

    private static string? NormalizeOptional(string? value) =>
        string.IsNullOrWhiteSpace(value) ? null : value.Trim();
}
