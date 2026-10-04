-- Reduce reader/writer blocking for the concurrent scraper pipeline.
-- Run while application traffic is stopped so SQL Server can obtain the
-- database-level lock without forcing active transactions to roll back.
IF EXISTS (
    SELECT 1
    FROM sys.databases
    WHERE name = DB_NAME()
      AND is_read_committed_snapshot_on = 0
)
BEGIN
    ALTER DATABASE CURRENT SET READ_COMMITTED_SNAPSHOT ON;
END;
