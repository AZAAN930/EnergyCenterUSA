namespace Backend.Tests;

public sealed class MultiMailboxFoundationMigrationTests
{
    [Fact]
    public async Task Migration_contains_the_phase_one_ownership_and_tenant_guards()
    {
        var path = Path.Combine(
            AppContext.BaseDirectory,
            "Database",
            "032_multi_mailbox_campaign_foundation.sql");
        var sql = await File.ReadAllTextAsync(path);

        Assert.Contains("THROW 51010", sql);
        Assert.Contains("WHERE status<>'removed'",sql);
        Assert.Contains("CREATE UNIQUE INDEX UX_mailpool_mailboxes_email_address", sql);
        Assert.Contains("UX_mailpool_mailboxes_current_email",sql);
        Assert.Contains("CREATE TABLE lead_management.campaign_mailboxes", sql);
        Assert.Contains("FOREIGN KEY(company_id,campaign_id,mailbox_id)", sql);
        Assert.Contains("ADD mailbox_id uniqueidentifier NULL", sql);
        Assert.Contains("SELECT campaign.company_id,campaign.id,campaign.mailbox_id,1",sql);
        Assert.Contains("UPDATE enrollment",sql);
        Assert.Contains("SET mailbox_id=campaign.mailbox_id",sql);
    }
}
