-- Replay each existing mailbox once so the improved Gmail DSN parser can
-- backfill delivery failures that were previously skipped.
IF COL_LENGTH('lead_management.campaign_mailbox_cursors','parser_version') IS NULL
BEGIN
    ALTER TABLE lead_management.campaign_mailbox_cursors
        ADD parser_version tinyint NOT NULL
            CONSTRAINT DF_campaign_mailbox_cursors_parser_version DEFAULT 1;
END;