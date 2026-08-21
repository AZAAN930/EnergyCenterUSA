using System.Net.Http.Json;
using System.Text.Json;
using Backend.Data;

namespace Backend.Services;

public sealed class BackgroundWebhookDispatcher(
    BackgroundServicesRepository repository,
    IHttpClientFactory httpClientFactory)
{
    public async Task DispatchAsync(
        string serviceCode,
        JsonElement payload,
        CancellationToken cancellationToken)
    {
        var webhookUrl = await repository.GetWebhookUrlAsync(serviceCode, cancellationToken);
        if (string.IsNullOrWhiteSpace(webhookUrl))
            throw new InvalidOperationException($"The {serviceCode} webhook is not configured.");

        var client = httpClientFactory.CreateClient("background-webhooks");
        using var response = await client.PostAsJsonAsync(webhookUrl, payload, cancellationToken);
        if (!response.IsSuccessStatusCode)
            throw new HttpRequestException(
                $"The configured webhook returned HTTP {(int)response.StatusCode}.",
                null,
                response.StatusCode);
    }
}
