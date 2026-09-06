IF COL_LENGTH('lead_management.prospects','idempotency_key') IS NULL
BEGIN
    ALTER TABLE lead_management.prospects ADD idempotency_key varchar(128) NULL;
END;
GO

IF NOT EXISTS (
    SELECT 1
    FROM sys.indexes
    WHERE object_id = OBJECT_ID('lead_management.prospects')
      AND name = 'UX_prospects_idempotency_key')
BEGIN
    CREATE UNIQUE INDEX UX_prospects_idempotency_key
        ON lead_management.prospects(idempotency_key)
        WHERE idempotency_key IS NOT NULL;
END;
GO
