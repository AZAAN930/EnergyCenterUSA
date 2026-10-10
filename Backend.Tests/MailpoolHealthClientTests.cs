using System.Net;
using System.Text;
using Backend.Contracts;
using Backend.Services;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;

namespace Backend.Tests;

public sealed class MailpoolHealthClientTests
{
    [Fact]
    public async Task MissingRemoteMailboxDoesNotOverrideSuccessfulLocalConnection()
    {
        using var http = new HttpClient(new JsonHandler());
        var configuration = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["Mailpool:Enabled"] = "true",
            ["Mailpool:ApiKey"] = "test-key",
            ["Mailpool:BaseUrl"] = "https://mailpool.test"
        }).Build();
        var client = new MailpoolHealthClient(http, configuration, NullLogger<MailpoolHealthClient>.Instance);
        var mailbox = new ControlHubMailboxResponse(Guid.NewGuid(), Guid.NewGuid(), "sender@example.com", "Example", "mailpool", "healthy", "connected", 0, 20, DateTimeOffset.UtcNow);
        var dashboard = new ControlHubDashboardResponse([], [], [mailbox], [], [], [], []);

        var result = await client.EnrichAsync(dashboard, CancellationToken.None);

        Assert.Equal("healthy", result.Mailboxes.Single().Health);
        Assert.Equal("connected", result.Mailboxes.Single().Status);
        Assert.Null(result.Mailboxes.Single().ProviderStatus);
    }

    private sealed class JsonHandler : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            var json = request.RequestUri?.AbsolutePath.EndsWith("/mailboxes", StringComparison.Ordinal) == true
                ? "{\"mailboxes\":[]}"
                : "{}";
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(json, Encoding.UTF8, "application/json")
            });
        }
    }
}
