SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('lead_management.campaign_mailboxes', 'is_active') IS NULL
    ALTER TABLE lead_management.campaign_mailboxes
        ADD is_active bit NOT NULL
            CONSTRAINT DF_campaign_mailboxes_is_active DEFAULT 1;

COMMIT TRANSACTION;
