IF COL_LENGTH('lead_management.prospects','email_opted_out') IS NULL
BEGIN
    ALTER TABLE lead_management.prospects ADD email_opted_out bit NOT NULL CONSTRAINT DF_prospects_email_opted_out DEFAULT 0, email_opted_out_at datetimeoffset NULL;
END;
GO
IF OBJECT_ID('lead_management.unsubscribe_emails','U') IS NULL
BEGIN
    CREATE TABLE lead_management.unsubscribe_emails(
        id bigint IDENTITY(1,1) PRIMARY KEY,
        email varchar(320) NOT NULL,
        prospect_id bigint NULL REFERENCES lead_management.prospects(id),
        source nvarchar(100) NOT NULL DEFAULT 'Email link',
        reason nvarchar(1000) NULL,
        ip_address varchar(64) NULL,
        user_agent nvarchar(500) NULL,
        token_id uniqueidentifier NOT NULL,
        unsubscribed_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
        resubscribed_at datetimeoffset NULL
    );
    CREATE UNIQUE INDEX UX_unsubscribe_active_email ON lead_management.unsubscribe_emails(email) WHERE resubscribed_at IS NULL;
    CREATE UNIQUE INDEX UX_unsubscribe_token ON lead_management.unsubscribe_emails(token_id);
    CREATE INDEX IX_unsubscribe_date ON lead_management.unsubscribe_emails(unsubscribed_at DESC,id DESC);
END;
