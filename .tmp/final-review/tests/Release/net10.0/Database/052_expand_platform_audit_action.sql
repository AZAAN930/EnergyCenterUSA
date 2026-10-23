SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('auth.platform_audit_logs','action') IS NOT NULL
    ALTER TABLE auth.platform_audit_logs ALTER COLUMN action varchar(64) NOT NULL;

COMMIT TRANSACTION;
