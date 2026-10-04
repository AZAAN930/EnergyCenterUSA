using Backend.Contracts;
using Backend.Controllers;
using Microsoft.AspNetCore.Authorization;

namespace Backend.Tests;

public sealed class MailpoolMailboxesControllerTests
{
    [Fact]
    public void Mailbox_api_is_restricted_to_super_admins()
    {
        var authorization = Assert.Single(
            typeof(MailpoolMailboxesController)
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
            MailpoolMailboxesController.Validate(request));
    }

    [Fact]
    public void Valid_mailpool_configuration_passes_validation() =>
        Assert.Null(MailpoolMailboxesController.Validate(ValidRequest()));

    private static ConnectMailpoolMailboxRequest ValidRequest() => new(
        "sender@example.com", "Sam Carter", "imap.example.com", 993, "ssl_tls",
        "sender@example.com", "secret", "smtp.example.com", 587, "starttls",
        true, null, null);
}
