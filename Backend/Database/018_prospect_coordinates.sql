SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('lead_management.prospects', 'latitude') IS NULL
    ALTER TABLE lead_management.prospects ADD latitude float NULL;
IF COL_LENGTH('lead_management.prospects', 'longitude') IS NULL
    ALTER TABLE lead_management.prospects ADD longitude float NULL;

COMMIT;
