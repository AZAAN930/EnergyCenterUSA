SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET QUOTED_IDENTIFIER ON;
SET NUMERIC_ROUNDABORT OFF;
SET XACT_ABORT ON;
BEGIN TRANSACTION;

-- A sending address can belong to only one company. Stop before changing data
-- so an existing ownership conflict must be resolved deliberately.
IF EXISTS (
    SELECT 1
    FROM app_config.mailpool_mailboxes
    WHERE status<>'removed'
    GROUP BY LOWER(LTRIM(RTRIM(email_address)))
    HAVING COUNT_BIG(*) > 1
)
    THROW 51010, 'Duplicate mailbox email addresses exist across companies. Resolve mailbox ownership before applying migration 032.', 1;

UPDATE app_config.mailpool_mailboxes
SET email_address=LOWER(LTRIM(RTRIM(email_address))),
    updated_at=SYSUTCDATETIME()
WHERE email_address<>LOWER(LTRIM(RTRIM(email_address)));

IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID('app_config.mailpool_mailboxes')
      AND name='UX_mailpool_mailboxes_company_email'
)
    DROP INDEX UX_mailpool_mailboxes_company_email
        ON app_config.mailpool_mailboxes;

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID('app_config.mailpool_mailboxes')
      AND name='UX_mailpool_mailboxes_email_address'
)
AND NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID('app_config.mailpool_mailboxes')
      AND name='UX_mailpool_mailboxes_current_email'
)
    CREATE UNIQUE INDEX UX_mailpool_mailboxes_email_address
        ON app_config.mailpool_mailboxes(email_address);

IF OBJECT_ID('lead_management.campaign_mailboxes', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.campaign_mailboxes
    (
        company_id uniqueidentifier NOT NULL,
        campaign_id bigint NOT NULL,
        mailbox_id uniqueidentifier NOT NULL,
        selection_order int NOT NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_campaign_mailboxes_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_campaign_mailboxes
            PRIMARY KEY(company_id,campaign_id,mailbox_id),
        CONSTRAINT UQ_campaign_mailboxes_order
            UNIQUE(company_id,campaign_id,selection_order),
        CONSTRAINT FK_campaign_mailboxes_campaign
            FOREIGN KEY(company_id,campaign_id)
            REFERENCES lead_management.campaigns(company_id,id),
        CONSTRAINT FK_campaign_mailboxes_mailbox
            FOREIGN KEY(company_id,mailbox_id)
            REFERENCES app_config.mailpool_mailboxes(company_id,id),
        CONSTRAINT CK_campaign_mailboxes_order CHECK(selection_order>=1)
    );

    CREATE INDEX IX_campaign_mailboxes_mailbox
        ON lead_management.campaign_mailboxes(company_id,mailbox_id,campaign_id);
END;

INSERT lead_management.campaign_mailboxes(
    company_id,campaign_id,mailbox_id,selection_order)
SELECT campaign.company_id,campaign.id,campaign.mailbox_id,1
FROM lead_management.campaigns campaign
WHERE NOT EXISTS (
    SELECT 1
    FROM lead_management.campaign_mailboxes selected
    WHERE selected.company_id=campaign.company_id
      AND selected.campaign_id=campaign.id
      AND selected.mailbox_id=campaign.mailbox_id
);

IF COL_LENGTH('lead_management.campaign_enrollments', 'mailbox_id') IS NULL
    EXEC(N'ALTER TABLE lead_management.campaign_enrollments
        ADD mailbox_id uniqueidentifier NULL;');

EXEC sys.sp_executesql N'
    UPDATE enrollment
    SET mailbox_id=campaign.mailbox_id
    FROM lead_management.campaign_enrollments enrollment
    JOIN lead_management.campaigns campaign
      ON campaign.company_id=enrollment.company_id
     AND campaign.id=enrollment.campaign_id
    WHERE enrollment.mailbox_id IS NULL;';

IF NOT EXISTS (
    SELECT 1 FROM sys.foreign_keys
    WHERE parent_object_id=OBJECT_ID('lead_management.campaign_enrollments')
      AND name='FK_campaign_enrollments_campaign_mailbox'
)
    EXEC(N'ALTER TABLE lead_management.campaign_enrollments WITH CHECK
        ADD CONSTRAINT FK_campaign_enrollments_campaign_mailbox
        FOREIGN KEY(company_id,campaign_id,mailbox_id)
        REFERENCES lead_management.campaign_mailboxes(company_id,campaign_id,mailbox_id);');

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID('lead_management.campaign_enrollments')
      AND name='IX_campaign_enrollments_mailbox'
)
    EXEC(N'CREATE INDEX IX_campaign_enrollments_mailbox
        ON lead_management.campaign_enrollments(company_id,mailbox_id,status,id)
        INCLUDE(campaign_id,prospect_id);');

COMMIT TRANSACTION;
