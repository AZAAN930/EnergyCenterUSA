using Backend.Contracts;
using Backend.Controllers;
using Microsoft.AspNetCore.Authorization;
using Backend.Security;

namespace Backend.Tests;

public sealed class ConnectedMailboxesControllerTests
{
    [Fact]
    public void Mailbox_reads_use_the_shared_read_policy_for_campaigns_inbox_and_settings()
    {
        var authorization = Assert.Single(
            typeof(ConnectedMailboxesController)
                .GetCustomAttributes(typeof(AuthorizeAttribute), true)
                .Cast<AuthorizeAttribute>());
        Assert.Equal("active-session", authorization.Policy);

        var getAuthorization = Assert.Single(
            typeof(ConnectedMailboxesController)
                .GetMethod(nameof(ConnectedMailboxesController.GetAll))!
                .GetCustomAttributes(typeof(AuthorizeAttribute), true)
                .Cast<AuthorizeAttribute>());
        Assert.Equal("mailboxes:read", getAuthorization.Policy);
    }

    [Theory]
    [InlineData(nameof(ConnectedMailboxesController.Connect))]
    [InlineData(nameof(ConnectedMailboxesController.Update))]
    [InlineData(nameof(ConnectedMailboxesController.Delete))]
    public void Mailbox_configuration_is_super_admin_only(string action)
    {
        var authorization = Assert.Single(
            typeof(ConnectedMailboxesController)
                .GetMethod(action)!
                .GetCustomAttributes(typeof(AuthorizeAttribute), true)
                .Cast<AuthorizeAttribute>());
        Assert.Equal("super_admin", authorization.Roles);
    }

    [Fact]
    public void Separate_smtp_credentials_are_required_when_not_shared()
    {
        var request = ValidRequest() with
        {
            UseImapCredentials = false,
            SmtpUsername = null,
            SmtpPassword = null
        };
        Assert.Equal(
            "SMTP username and password are required.",
            ConnectedMailboxesController.Validate(request));
    }

    [Fact]
    public void Valid_mailbox_configuration_passes_validation() =>
        Assert.Null(ConnectedMailboxesController.Validate(ValidRequest()));

    [Fact]
    public async Task Live_connectivity_reports_failures_without_changing_persisted_mailbox_status()
    {
        var settings = new MailboxConnectionSettings(
            Guid.NewGuid(), "sender@example.com", "Sender", "imap.example.com", 993, "ssl_tls",
            "sender@example.com", "secret", "smtp.example.com", 587, "starttls",
            "sender@example.com", "secret");
        var testCount = 0;

        var connected = await ConnectedMailboxesController.CheckConnectivityAsync(
            Mailbox("connected"),
            (_, _) => Task.FromResult<MailboxConnectionSettings?>(settings),
            (_, _) => { testCount++; return Task.CompletedTask; },
            CancellationToken.None);
        var failed = await ConnectedMailboxesController.CheckConnectivityAsync(
            Mailbox("connected"),
            (_, _) => Task.FromResult<MailboxConnectionSettings?>(settings),
            (_, _) => Task.FromException(new MailKit.Security.AuthenticationException("Rejected")),
            CancellationToken.None);
        var unreadable = await ConnectedMailboxesController.CheckConnectivityAsync(
            Mailbox("connected"),
            (_, _) => Task.FromException<MailboxConnectionSettings?>(
                new System.Security.Cryptography.CryptographicException("Wrong key")),
            (_, _) => throw new InvalidOperationException("Unreadable credentials must not be tested."),
            CancellationToken.None);
        var missing = await ConnectedMailboxesController.CheckConnectivityAsync(
            Mailbox("connected"),
            (_, _) => Task.FromResult<MailboxConnectionSettings?>(null),
            (_, _) => throw new InvalidOperationException("Missing credentials must not be tested."),
            CancellationToken.None);
        var disabled = await ConnectedMailboxesController.CheckConnectivityAsync(
            Mailbox("disabled"),
            (_, _) => throw new InvalidOperationException("Disabled mailboxes must not load credentials."),
            (_, _) => throw new InvalidOperationException("Disabled mailboxes must not be tested."),
            CancellationToken.None);

        Assert.Equal("connected", connected.Status);
        Assert.Equal("connected", connected.ConnectivityStatus);
        Assert.Equal("connected", failed.Status);
        Assert.Equal("disconnected", failed.ConnectivityStatus);
        Assert.Equal("disconnected", unreadable.ConnectivityStatus);
        Assert.Equal("disconnected", missing.ConnectivityStatus);
        Assert.Equal("disabled", disabled.Status);
        Assert.Equal("disconnected", disabled.ConnectivityStatus);
        Assert.Equal(1, testCount);
    }

    [Fact]
    public void Control_hub_mailbox_management_is_super_admin_only()
    {
        var controller = typeof(ControlHubController);
        var authorization = Assert.Single(
            controller.GetCustomAttributes(typeof(AuthorizeAttribute), true)
                .Cast<AuthorizeAttribute>());

        Assert.Equal("super_admin", authorization.Roles);
        Assert.NotEmpty(controller.GetCustomAttributes(typeof(TenantNeutralAttribute), true));
    }

    private static ConnectConnectedMailboxRequest ValidRequest() => new(
        "sender@example.com", "Sam Carter", "imap.example.com", 993, "ssl_tls",
        "sender@example.com", "secret", "smtp.example.com", 587, "starttls",
        true, null, null);

    private static ConnectedMailboxResponse Mailbox(string status) => new(
        Guid.NewGuid(), Guid.NewGuid(), "imap_smtp", "sender@example.com", "Sender",
        "imap.example.com", 993, "ssl_tls", "sender@example.com",
        "smtp.example.com", 587, "starttls", true, null, status, "unchecked",
        DateTimeOffset.UtcNow, DateTimeOffset.UtcNow, 100, 0, 100, 0);
}
