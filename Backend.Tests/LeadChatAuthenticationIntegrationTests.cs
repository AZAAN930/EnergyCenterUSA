using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Claims;
using System.Text.Json;
using Backend.Controllers;
using Backend.Data;
using Backend.Security;
using Backend.Services;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Hosting;

namespace Backend.Tests;

public sealed class LeadChatAuthenticationIntegrationTests
{
    private const string JwtKey = "integration-test-signing-key-at-least-32-bytes";

    [SqlServerFact]
    public async Task Internal_duplicate_lookup_rejects_unauthenticated_requests()
    {
        await using var application = new LeadChatApplication();
        var response = await application.CreateClient().PostAsJsonAsync(
            "/api/internal/prospects/duplicates:lookup",
            new { emails = new[] { "redacted@example.test" } });
        Assert.Equal(HttpStatusCode.Unauthorized, response.StatusCode);
    }

    [SqlServerFact]
    public async Task Generated_jwt_reaches_lead_chat_controller_through_authentication_middleware()
    {
        await using var application = new LeadChatApplication();
        var client = application.CreateClient();
        var user = new AuthUser(
            Guid.NewGuid(),
            "integration@example.test",
            "integration-user",
            "Integration User",
            ["user"],
            ["scraper"],
            false);
        var token = new JwtTokenService(application.JwtConfiguration).Create(user,Guid.NewGuid());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token);

        var response = await client.PostAsJsonAsync(
            "/api/lead-chat/messages",
            new
            {
                clientMessageId = "integration-message",
                message = "Find leads",
                user_id = Guid.NewGuid()
            });

        Assert.Equal(HttpStatusCode.UnprocessableEntity, response.StatusCode);
        using var forwarded = JsonDocument.Parse(application.LeadEngine.RequestBody!);
        Assert.Equal(user.Id, forwarded.RootElement.GetProperty("user_id").GetGuid());
    }

    [SqlServerFact]
    public async Task Ai_provider_outage_returns_a_clear_user_facing_message()
    {
        await using var application = new LeadChatApplication();
        application.LeadEngine.ResponseStatus = HttpStatusCode.ServiceUnavailable;
        var client = application.CreateClient();
        var user = new AuthUser(
            Guid.NewGuid(),
            "integration@example.test",
            "integration-user",
            "Integration User",
            ["user"],
            ["scraper"],
            false);
        var token = new JwtTokenService(application.JwtConfiguration).Create(user,Guid.NewGuid());
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token);

        var response = await client.PostAsJsonAsync(
            "/api/lead-chat/messages",
            new { clientMessageId = "ai-outage", message = "Find toy shops" });

        Assert.Equal(HttpStatusCode.ServiceUnavailable, response.StatusCode);
        using var payload = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        Assert.Equal(
            "The AI service is temporarily unavailable. Please try again in a moment.",
            payload.RootElement.GetProperty("message").GetString());
    }

    private sealed class LeadChatApplication : WebApplicationFactory<LeadChatController>
    {
        internal RejectingLeadEngineHandler LeadEngine { get; } = new();

        public IConfiguration JwtConfiguration { get; } = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["Jwt:Key"] = JwtKey,
                ["Jwt:Issuer"] = "ECUSA.IntegrationTests",
                ["Jwt:Audience"] = "ECUSA.IntegrationTests.Client"
            })
            .Build();

        protected override void ConfigureWebHost(IWebHostBuilder builder)
        {
            builder.UseSetting("ConnectionStrings:ECUSA", "Server=unused");
            builder.UseSetting("Jwt:Key", JwtKey);
            builder.UseSetting("Jwt:Issuer", JwtConfiguration["Jwt:Issuer"]);
            builder.UseSetting("Jwt:Audience", JwtConfiguration["Jwt:Audience"]);
            builder.UseSetting("LeadEngine:BaseUrl", "https://lead-engine.test");
            builder.ConfigureTestServices(services =>
            {
                services.RemoveAll<IHostedService>();
                services.RemoveAll<SqlConnectionFactory>();
                var testConnection = Environment.GetEnvironmentVariable(SqlServerFactAttribute.ConnectionStringEnvironmentVariable)!;
                if (!new Microsoft.Data.SqlClient.SqlConnectionStringBuilder(testConnection).InitialCatalog.Contains("test", StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("A disposable test database is required.");
                services.AddSingleton(new SqlConnectionFactory(testConnection));
                services.RemoveAll<IUserDailyProspectLimitReader>();
                services.RemoveAll<IAuthSessionValidator>();
                services.RemoveAll<ITenantContextResolver>();
                services.AddSingleton<IUserDailyProspectLimitReader>(new UnlimitedProspectLimitReader());
                services.AddSingleton<IAuthSessionValidator>(new ActiveSessionValidator());
                services.AddSingleton<ITenantContextResolver>(new TestTenantContextResolver());
                services.AddHttpClient("lead-engine")
                    .ConfigurePrimaryHttpMessageHandler(() => LeadEngine);
            });
        }
    }

    private sealed class UnlimitedProspectLimitReader : IUserDailyProspectLimitReader
    {
        public Task<int?> GetDailyProspectLimitAsync(Guid id, CancellationToken token)
        {
            return Task.FromResult<int?>(null);
        }
    }

    private sealed class ActiveSessionValidator : IAuthSessionValidator
    {
        public Task<bool> IsActiveAsync(Guid sessionId,Guid userId,CancellationToken token)
        {
            return Task.FromResult(true);
        }
    }

    private sealed class TestTenantContextResolver : ITenantContextResolver
    {
        public Task<TenantResolution> ResolveAsync(
            ClaimsPrincipal principal,
            Guid? selectedCompanyId,
            CancellationToken cancellationToken)
        {
            var userId = Guid.Parse(principal.FindFirstValue(ClaimTypes.NameIdentifier)!);
            var context = new TenantContext(
                selectedCompanyId ?? Guid.NewGuid(),
                "Test Company",
                "test-company",
                userId,
                false,
                "agent",
                new HashSet<string>(["lead_search.jobs.read","lead_search.jobs.create"],StringComparer.Ordinal));
            return Task.FromResult(TenantResolution.Success(context));
        }
    }

    internal sealed class RejectingLeadEngineHandler : HttpMessageHandler
    {
        public string? RequestBody { get; private set; }
        public HttpStatusCode ResponseStatus { get; set; } = HttpStatusCode.UnprocessableEntity;

        protected override async Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request,
            CancellationToken cancellationToken)
        {
            RequestBody = await request.Content!.ReadAsStringAsync(cancellationToken);
            return new HttpResponseMessage(ResponseStatus);
        }
    }
}
