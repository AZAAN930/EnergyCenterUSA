SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID('lead_management.campaign_mailbox_cursors','U') IS NULL
BEGIN
    CREATE TABLE lead_management.campaign_mailbox_cursors
    (
        company_id uniqueidentifier NOT NULL,
        mailbox_id uniqueidentifier NOT NULL,
        last_uid bigint NOT NULL CONSTRAINT DF_campaign_mailbox_cursors_last_uid DEFAULT 0,
        updated_at datetimeoffset NOT NULL CONSTRAINT DF_campaign_mailbox_cursors_updated_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_campaign_mailbox_cursors PRIMARY KEY(company_id,mailbox_id),
        CONSTRAINT FK_campaign_mailbox_cursors_mailbox FOREIGN KEY(company_id,mailbox_id)
            REFERENCES app_config.mailpool_mailboxes(company_id,id),
        CONSTRAINT CK_campaign_mailbox_cursors_last_uid CHECK(last_uid>=0)
    );
END;

COMMIT TRANSACTION;
