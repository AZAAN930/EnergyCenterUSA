SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF EXISTS (
    SELECT 1
    FROM sys.check_constraints
    WHERE parent_object_id=OBJECT_ID('app_config.mailpool_mailboxes')
      AND name='CK_mailpool_mailboxes_status'
)
    ALTER TABLE app_config.mailpool_mailboxes
        DROP CONSTRAINT CK_mailpool_mailboxes_status;

ALTER TABLE app_config.mailpool_mailboxes WITH CHECK
    ADD CONSTRAINT CK_mailpool_mailboxes_status
    CHECK(status IN ('connected','error','disabled','removed'));

COMMIT TRANSACTION;