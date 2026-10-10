namespace Backend.Tests;

public sealed class CampaignMailboxLifecycleMigrationTests
{
    [Fact]
    public async Task Migration_preserves_historical_mailbox_assignments()
    {
        var path = Path.Combine(
            AppContext.BaseDirectory,
            "Database",
            "033_campaign_mailbox_lifecycle.sql");
        var sql = await File.ReadAllTextAsync(path);

        Assert.Contains("ADD is_active bit NOT NULL", sql);
        Assert.Contains("DEFAULT 1", sql);
        Assert.DoesNotContain("DELETE FROM lead_management.campaign_mailboxes",sql,StringComparison.OrdinalIgnoreCase);
    }
}
