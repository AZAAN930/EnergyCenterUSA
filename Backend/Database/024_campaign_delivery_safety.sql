SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('lead_management.campaigns', 'daily_send_limit') IS NULL
    ALTER TABLE lead_management.campaigns ADD
        daily_send_limit int NOT NULL CONSTRAINT DF_campaigns_daily_send_limit DEFAULT 50,
        min_send_interval_seconds int NOT NULL CONSTRAINT DF_campaigns_min_send_interval_seconds DEFAULT 60;

IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name='CK_campaigns_daily_send_limit')
    EXEC(N'ALTER TABLE lead_management.campaigns ADD CONSTRAINT CK_campaigns_daily_send_limit CHECK(daily_send_limit BETWEEN 1 AND 1000);');

IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name='CK_campaigns_min_send_interval_seconds')
    EXEC(N'ALTER TABLE lead_management.campaigns ADD CONSTRAINT CK_campaigns_min_send_interval_seconds CHECK(min_send_interval_seconds BETWEEN 0 AND 86400);');

COMMIT TRANSACTION;
