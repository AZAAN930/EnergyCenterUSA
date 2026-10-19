using System.IdentityModel.Tokens.Jwt;
using System.Net;
using System.Security.Claims;
using System.Text;
using System.Text.Json;
using Backend.Contracts;
using Backend.Controllers;
using Backend.Data;
using Backend.Security;
using Backend.Services;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.AspNetCore.DataProtection;

namespace Backend.Tests;

public sealed class LeadEngineIdentityForwardingTests
{
    [Fact]
    public async Task Lead_chat_forwards_authenticated_subject_as_user_id()
    {
        var authenticatedUserId = Guid.NewGuid();
        var principal = Principal(
            new Claim(JwtRegisteredClaimNames.Sub, authenticatedUserId.ToString()));
        var handler = new CapturingHandler();
        var client = CreateLeadChatClient(handler);
        var request = new LeadChatMessageRequest(null, "message-1", "Find leads");

        Assert.True(AuthenticatedUserIdentity.TryGetUserId(principal, out var forwardedUserId));
        await client.SendMessageAsync(request, forwardedUserId, CancellationToken.None, 100);

        using var forwarded = JsonDocument.Parse(handler.RequestBody!);
        Assert.Equal(
            authenticatedUserId,
            forwarded.RootElement.GetProperty("user_id").GetGuid());
        Assert.Equal(100, forwarded.RootElement.GetProperty("daily_prospect_limit").GetInt32());
    }

    [Fact]
    public async Task Conversation_history_forwards_authenticated_user_as_owner_filter()
    {
        var authenticatedUserId = Guid.NewGuid();
        var handler = new CapturingHandler("[]");
        var client = CreateLeadChatClient(handler);

        var result = await client.GetConversationsAsync(authenticatedUserId, 10, CancellationToken.None);

        Assert.Empty(result);
        Assert.Contains($"owner_user_id={authenticatedUserId:D}", handler.RequestUri?.Query);
        Assert.Contains("limit=10", handler.RequestUri?.Query);
    }

    [Fact]
    public async Task Daily_quota_forwards_authenticated_user_and_configured_limit()
    {
        var authenticatedUserId = Guid.NewGuid();
        var handler = new CapturingHandler(
            """{"daily_limit":100,"used_today":28,"reserved":12,"remaining":60}""");
        var client = CreateLeadChatClient(handler);

        var result = await client.GetDailyQuotaAsync(
            authenticatedUserId,
            100,
            CancellationToken.None);

        Assert.Contains($"owner_user_id={authenticatedUserId:D}", handler.RequestUri?.Query);
        Assert.Contains("daily_prospect_limit=100", handler.RequestUri?.Query);
        Assert.Equal(60, result.Remaining);
    }

    [Fact]
    public void Client_user_id_cannot_override_authenticated_scraper_owner()
    {
        var authenticatedUserId = Guid.NewGuid();
        var spoofedUserId = Guid.NewGuid();
        using var request = JsonDocument.Parse($$"""{"mode":"scheduled","user_id":"{{spoofedUserId}}"}""");

        var forwarded = LeadEngineRequestIdentity.AddAuthenticatedUserId(
            request.RootElement,
            authenticatedUserId);

        Assert.Equal(authenticatedUserId, forwarded.GetProperty("user_id").GetGuid());
        Assert.Equal("scheduled", forwarded.GetProperty("mode").GetString());
    }

    [Fact]
    public void Authenticated_identity_accepts_one_valid_supported_identity_claim()
    {
        var expected = Guid.NewGuid();
        var valid = Principal(new Claim(JwtRegisteredClaimNames.Sub, expected.ToString()));
        var nameIdentifierOnly = Principal(new Claim(ClaimTypes.NameIdentifier, expected.ToString()));
        var invalid = Principal(new Claim(JwtRegisteredClaimNames.Sub, "not-a-guid"));

        Assert.True(AuthenticatedUserIdentity.TryGetUserId(valid, out var actual));
        Assert.Equal(expected, actual);
        Assert.True(AuthenticatedUserIdentity.TryGetUserId(nameIdentifierOnly, out var mappedActual));
        Assert.Equal(expected, mappedActual);
        Assert.False(AuthenticatedUserIdentity.TryGetUserId(invalid, out _));
        Assert.False(AuthenticatedUserIdentity.TryGetUserId(new ClaimsPrincipal(), out _));
    }

    [Fact]
    public void Authenticated_identity_rejects_missing_duplicate_and_conflicting_claims()
    {
        var first = Guid.NewGuid();
        var second = Guid.NewGuid();

        Assert.False(AuthenticatedUserIdentity.TryGetUserId(Principal(), out _));
        Assert.False(AuthenticatedUserIdentity.TryGetUserId(Principal(
            new Claim(JwtRegisteredClaimNames.Sub, first.ToString()),
            new Claim(JwtRegisteredClaimNames.Sub, first.ToString())), out _));
        Assert.False(AuthenticatedUserIdentity.TryGetUserId(Principal(
            new Claim(JwtRegisteredClaimNames.Sub, first.ToString()),
            new Claim(ClaimTypes.NameIdentifier, first.ToString())), out _));
        Assert.False(AuthenticatedUserIdentity.TryGetUserId(Principal(
            new Claim(JwtRegisteredClaimNames.Sub, first.ToString()),
            new Claim(ClaimTypes.NameIdentifier, second.ToString())), out _));
    }

    [Fact]
    public async Task Scraper_dispatch_rejects_authenticated_principal_with_invalid_sub()
    {
        var factory = new SqlConnectionFactory("Server=unused");
        var tenant = new TestTenantContext(Guid.NewGuid());
        var repository = new BackgroundServicesRepository(factory,tenant);
        var controller = new BackgroundServicesController(
            repository,
            new DndEmailsRepository(factory,tenant),
            new BackgroundWebhookDispatcher(repository, new TestHttpClientFactory(new HttpClient())),
            new ConfigurationBuilder().Build(),
            tenant,
            new UnsubscribeTokenService(new EphemeralDataProtectionProvider()),
            new TestHttpClientFactory(new HttpClient()),
            NullLogger<BackgroundServicesController>.Instance)
        {
            ControllerContext = new ControllerContext
            {
                HttpContext = new DefaultHttpContext
                {
                    User = Principal(new Claim(JwtRegisteredClaimNames.Sub, "not-a-guid"))
                }
            }
        };
        using var payload = JsonDocument.Parse("{\"mode\":\"single_zip\"}");

        var result = await controller.DispatchScraper(payload.RootElement, CancellationToken.None);

        Assert.IsType<UnauthorizedResult>(result);
    }

    private static ClaimsPrincipal Principal(params Claim[] claims) =>
        new(new ClaimsIdentity(claims, "Bearer"));

    private static LeadChatServiceClient CreateLeadChatClient(HttpMessageHandler handler) =>
        new(
            new TestHttpClientFactory(new HttpClient(handler)),
            new ConfigurationBuilder()
                .AddInMemoryCollection(new Dictionary<string, string?>
                {
                    ["LeadEngine:BaseUrl"] = "https://lead-engine.test"
                })
                .Build(),
            new TestTenantContext(Guid.Parse("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")));

    private sealed class TestHttpClientFactory(HttpClient client) : IHttpClientFactory
    {
        public HttpClient CreateClient(string name) => client;
    }

    private sealed class CapturingHandler(string? responseContent = null) : HttpMessageHandler
    {
        public string? RequestBody { get; private set; }
        public Uri? RequestUri { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request,
            CancellationToken cancellationToken)
        {
            RequestUri = request.RequestUri;
            RequestBody = request.Content is null
                ? null
                : await request.Content.ReadAsStringAsync(cancellationToken);
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(
                    responseContent ?? """{"conversation_id":"11111111-1111-1111-1111-111111111111","state":"collecting","assistant_message":"Okay","missing_fields":[],"structured_request":null,"job_id":null}""",
                    Encoding.UTF8,
                    "application/json")
            };
        }
    }
}
