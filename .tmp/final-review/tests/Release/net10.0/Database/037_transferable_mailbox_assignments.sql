SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID('app_config.mailpool_mailboxes')
      AND name='UX_mailpool_mailboxes_email_address'
)
    DROP INDEX UX_mailpool_mailboxes_email_address
        ON app_config.mailpool_mailboxes;

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID('app_config.mailpool_mailboxes')
      AND name='UX_mailpool_mailboxes_current_email'
)
    CREATE UNIQUE INDEX UX_mailpool_mailboxes_current_email
        ON app_config.mailpool_mailboxes(email_address)
        WHERE status<>'removed';

COMMIT TRANSACTION;
