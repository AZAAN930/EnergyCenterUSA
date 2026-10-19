namespace Backend.Tests;

public sealed class TransferableMailboxAssignmentsMigrationTests
{
    private static string Sql()
    {
        var path=Path.Combine(AppContext.BaseDirectory,"Database","037_transferable_mailbox_assignments.sql");
        return File.ReadAllText(path);
    }

    [Fact]
    public void Migration_keeps_email_unique_only_for_current_assignments()
    {
        var sql=Sql();
        Assert.Contains("DROP INDEX UX_mailpool_mailboxes_email_address",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("CREATE UNIQUE INDEX UX_mailpool_mailboxes_current_email",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("WHERE status<>'removed'",sql,StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Migration_is_transactional_and_idempotent()
    {
        var sql=Sql();
        Assert.Contains("SET XACT_ABORT ON",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("BEGIN TRANSACTION",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("COMMIT TRANSACTION",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("IF EXISTS",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("IF NOT EXISTS",sql,StringComparison.OrdinalIgnoreCase);
    }
}
