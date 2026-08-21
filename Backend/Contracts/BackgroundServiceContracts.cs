namespace Backend.Contracts;

public sealed record BackgroundServiceResponse(
    string Code,
    string Name,
    string WebhookUrl,
    DateTimeOffset UpdatedAt);

public sealed record BackgroundServicesConfigurationResponse(
    BackgroundServiceResponse Scraper,
    BackgroundServiceResponse SendEmail);

public sealed record UpdateBackgroundServicesRequest(
    string ScraperWebhookUrl,
    string SendEmailWebhookUrl);
