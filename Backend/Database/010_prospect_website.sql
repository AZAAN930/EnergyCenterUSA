SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('lead_management.prospects', 'website') IS NULL
BEGIN
    ALTER TABLE lead_management.prospects
        ADD website nvarchar(2048) NULL;
END;

COMMIT;
