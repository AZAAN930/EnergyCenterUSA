SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('lead_management.mailbox_test_messages','unsubscribe_feedback_code') IS NULL
    ALTER TABLE lead_management.mailbox_test_messages ADD unsubscribe_feedback_code varchar(40) NULL;
IF COL_LENGTH('lead_management.mailbox_test_messages','unsubscribe_feedback_text') IS NULL
    ALTER TABLE lead_management.mailbox_test_messages ADD unsubscribe_feedback_text nvarchar(500) NULL;
IF COL_LENGTH('lead_management.mailbox_test_messages','unsubscribe_feedback_at') IS NULL
    ALTER TABLE lead_management.mailbox_test_messages ADD unsubscribe_feedback_at datetimeoffset NULL;

IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name='CK_mailbox_test_messages_feedback_code')
    EXEC(N'ALTER TABLE lead_management.mailbox_test_messages ADD CONSTRAINT CK_mailbox_test_messages_feedback_code
        CHECK(unsubscribe_feedback_code IS NULL OR unsubscribe_feedback_code IN(''too_many'',''not_relevant'',''never_signed_up'',''not_interested'',''other''))');

COMMIT TRANSACTION;
