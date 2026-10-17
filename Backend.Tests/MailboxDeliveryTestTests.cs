using Backend.Controllers;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;

namespace Backend.Tests;

public sealed class MailboxDeliveryTestTests
{
    [Fact]
    public void Mailbox_test_management_is_super_admin_only()
    {
        var authorization=Assert.Single(typeof(MailboxTestsController)
            .GetCustomAttributes(typeof(AuthorizeAttribute),true).Cast<AuthorizeAttribute>());
        Assert.Equal("super_admin",authorization.Roles);
    }

    [Fact]
    public void Test_email_escapes_content_and_uses_test_only_tracking_routes()
    {
        var token=Guid.Parse("11111111-2222-3333-4444-555555555555");
        var html=MailboxTestEmail.Html("Hello <script>alert(1)</script>","https://example.test/book","Book now",token,"https://track.example.test/");

        Assert.DoesNotContain("<script>",html,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("Hello &lt;script&gt;",html,StringComparison.Ordinal);
        Assert.Contains($"/api/mailbox-test-tracking/open/{token:D}",html,StringComparison.Ordinal);
        Assert.Contains($"/api/mailbox-test-tracking/click/{token:D}",html,StringComparison.Ordinal);
        Assert.Contains($"/api/mailbox-test-tracking/unsubscribe/{token:D}",html,StringComparison.Ordinal);
        Assert.DoesNotContain("https://example.test/book",html,StringComparison.Ordinal);
    }

    [Fact]
    public void Test_email_omits_click_link_when_no_destination_is_configured()
    {
        var html=MailboxTestEmail.Html("Hello",null,null,Guid.NewGuid(),"https://track.example.test");
        Assert.DoesNotContain("mailbox-test-tracking/click",html,StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Migration_is_idempotent_and_keeps_test_data_separate_from_campaigns()
    {
        var path=Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,"..","..","..","..","Backend","Database","047_mailbox_delivery_tests.sql"));
        var sql=File.ReadAllText(path);
        Assert.Contains("IF OBJECT_ID('lead_management.mailbox_test_runs', 'U') IS NULL",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("IF OBJECT_ID('lead_management.mailbox_test_messages', 'U') IS NULL",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("IF OBJECT_ID('lead_management.mailbox_test_tracking_requests', 'U') IS NULL",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("ON DELETE SET NULL",sql,StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("ALTER TABLE lead_management.campaign",sql,StringComparison.OrdinalIgnoreCase);
    }
}
