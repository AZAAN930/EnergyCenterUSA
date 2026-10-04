namespace Backend.Contracts;

public sealed record BackgroundServiceResponse(
    string Code,
    string Name,
    string WebhookUrl,
    DateTimeOffset UpdatedAt);

public sealed record BackgroundServicesConfigurationResponse(
    BackgroundServiceResponse Scraper,
    BackgroundServiceResponse SendEmail,
    ScraperConfigurationResponse ScraperConfiguration);

public sealed record ScraperConfigurationResponse(string DiscoveryProvider,string? GooglePlacesBaseUrl,bool GooglePlacesApiKeyConfigured,string? SerperBaseUrl,bool SerperApiKeyConfigured,string IntentProvider,string? PrimaryBaseUrl,string? PrimaryModel,bool PrimaryApiKeyConfigured,string? FallbackProvider,string? FallbackBaseUrl,string? FallbackModel,bool FallbackApiKeyConfigured,DateTimeOffset UpdatedAt);

public sealed record UpdateBackgroundServicesRequest(
    string ScraperWebhookUrl,
    string SendEmailWebhookUrl,
    string DiscoveryProvider,
    string? GooglePlacesApiKey,
    string? GooglePlacesBaseUrl,
    string? SerperApiKey,
    string? SerperBaseUrl,
    string IntentProvider,
    string? PrimaryModel,
    string? PrimaryBaseUrl,
    string? PrimaryApiKey,
    string? FallbackProvider,
    string? FallbackModel,
    string? FallbackBaseUrl,
    string? FallbackApiKey);

public sealed record TestGooglePlacesApiKeyRequest(string ApiKey);

public sealed record TestGooglePlacesApiKeyResponse(
    bool Valid,
    int HttpStatus,
    string Status,
    string Message,
    int ResultCount);
