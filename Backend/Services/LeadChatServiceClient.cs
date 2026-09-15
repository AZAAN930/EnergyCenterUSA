using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Backend.Contracts;

namespace Backend.Services;

public sealed class LeadChatServiceClient(
    IHttpClientFactory httpClientFactory,
    IConfiguration configuration)
{
    public async Task<LeadChatMessageResponse> SendMessageAsync(
        LeadChatMessageRequest request,
        Guid? userId,
        CancellationToken cancellationToken)
    {
        var client = httpClientFactory.CreateClient("lead-engine");
        var endpoint = new Uri(GetBaseUri(), "/api/v1/conversations/messages");
        var payload = new LeadEngineMessageRequest(
            request.ConversationId,
            request.ClientMessageId,
            request.Message,
            request.TrustedLocationHint,
            userId);

        using var response = await client.PostAsJsonAsync(endpoint, payload, cancellationToken);
        if (!response.IsSuccessStatusCode)
            throw new LeadEngineResponseException(response.StatusCode);

        var result = await ReadResponseAsync<LeadEngineMessageResponse>(response, cancellationToken);
        if (request.ConversationId is Guid conversationId
            && result.ConversationId != conversationId)
            throw InvalidResponse();
        return result.ToContract();
    }

    public async Task<LeadChatConversationRecoveryResponse> GetConversationAsync(
        Guid conversationId,
        CancellationToken cancellationToken)
    {
        var client = httpClientFactory.CreateClient("lead-engine");
        var endpoint = new Uri(GetBaseUri(), $"/api/v1/conversations/{conversationId:D}");
        using var response = await client.GetAsync(endpoint, cancellationToken);
        if (!response.IsSuccessStatusCode)
            throw new LeadEngineResponseException(response.StatusCode);

        var result = await ReadResponseAsync<LeadEngineConversationRecoveryResponse>(
            response,
            cancellationToken);
        if (result.ConversationId != conversationId)
            throw InvalidResponse();
        return result.ToContract();
    }

    public async Task<IReadOnlyList<LeadChatConversationSummaryResponse>> GetConversationsAsync(
        Guid userId,
        int limit,
        CancellationToken cancellationToken)
    {
        var client = httpClientFactory.CreateClient("lead-engine");
        var endpoint = new Uri(
            GetBaseUri(),
            $"/api/v1/conversations?owner_user_id={userId:D}&limit={limit}");
        using var response = await client.GetAsync(endpoint, cancellationToken);
        if (!response.IsSuccessStatusCode)
            throw new LeadEngineResponseException(response.StatusCode);

        var result = await ReadResponseAsync<LeadEngineConversationSummaryResponse[]>(
            response,
            cancellationToken);
        return result.Select(item => item.ToContract()).ToArray();
    }

    public async Task<LeadChatJobProgressResponse> GetJobAsync(
        Guid jobId,
        CancellationToken cancellationToken)
    {
        var client = httpClientFactory.CreateClient("lead-engine");
        var endpoint = new Uri(GetBaseUri(), $"/api/v1/jobs/{jobId:D}");
        using var response = await client.GetAsync(endpoint, cancellationToken);
        if (!response.IsSuccessStatusCode)
            throw new LeadEngineResponseException(response.StatusCode);

        var result = await ReadResponseAsync<LeadEngineJobProgressResponse>(
            response,
            cancellationToken);
        if (result.JobId != jobId)
            throw InvalidResponse();
        return result.ToContract();
    }

    public async Task<LeadChatJobProgressResponse> CancelJobAsync(
        Guid jobId,
        CancellationToken cancellationToken)
    {
        var client = httpClientFactory.CreateClient("lead-engine");
        var endpoint = new Uri(GetBaseUri(), $"/api/v1/jobs/{jobId:D}/cancel");
        using var response = await client.PostAsync(endpoint, content: null, cancellationToken);
        if (!response.IsSuccessStatusCode)
            throw new LeadEngineResponseException(response.StatusCode);

        var result = await ReadResponseAsync<LeadEngineJobProgressResponse>(
            response,
            cancellationToken);
        if (result.JobId != jobId)
            throw InvalidResponse();
        return result.ToContract();
    }

    private Uri GetBaseUri()
    {
        var baseUrl = configuration["LeadEngine:BaseUrl"]?.Trim();
        if (!Uri.TryCreate(baseUrl, UriKind.Absolute, out var baseUri)
            || (baseUri.Scheme != Uri.UriSchemeHttp && baseUri.Scheme != Uri.UriSchemeHttps))
            throw new InvalidOperationException(
                "LeadEngine:BaseUrl is not configured with a valid HTTP or HTTPS URL.");
        return baseUri;
    }

    private static async Task<T> ReadResponseAsync<T>(
        HttpResponseMessage response,
        CancellationToken cancellationToken)
    {
        try
        {
            return await response.Content.ReadFromJsonAsync<T>(
                cancellationToken: cancellationToken)
                ?? throw new JsonException("The lead service returned an empty response.");
        }
        catch (JsonException exception)
        {
            throw InvalidResponse(exception);
        }
    }

    private static HttpRequestException InvalidResponse(Exception? innerException = null) =>
        new(
            "The lead service returned an invalid response.",
            innerException,
            HttpStatusCode.BadGateway);
}

public sealed class LeadEngineResponseException(HttpStatusCode statusCode)
    : Exception($"The lead service returned HTTP {(int)statusCode}.")
{
    public HttpStatusCode StatusCode { get; } = statusCode;
}
