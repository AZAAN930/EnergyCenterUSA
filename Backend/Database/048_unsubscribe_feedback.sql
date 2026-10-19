SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('lead_management.unsubscribe_emails','feedback_code') IS NULL
    ALTER TABLE lead_management.unsubscribe_emails ADD feedback_code varchar(40) NULL;
IF COL_LENGTH('lead_management.unsubscribe_emails','feedback_text') IS NULL
    ALTER TABLE lead_management.unsubscribe_emails ADD feedback_text nvarchar(500) NULL;
IF COL_LENGTH('lead_management.unsubscribe_emails','feedback_at') IS NULL
    ALTER TABLE lead_management.unsubscribe_emails ADD feedback_at datetimeoffset NULL;
IF COL_LENGTH('lead_management.unsubscribe_emails','campaign_id') IS NULL
    ALTER TABLE lead_management.unsubscribe_emails ADD campaign_id bigint NULL;
IF COL_LENGTH('lead_management.unsubscribe_emails','message_id') IS NULL
    ALTER TABLE lead_management.unsubscribe_emails ADD message_id bigint NULL;

IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name='CK_unsubscribe_emails_feedback_code')
    EXEC(N'ALTER TABLE lead_management.unsubscribe_emails ADD CONSTRAINT CK_unsubscribe_emails_feedback_code
        CHECK(feedback_code IS NULL OR feedback_code IN(''too_many'',''not_relevant'',''never_signed_up'',''not_interested'',''other''))');

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.unsubscribe_emails') AND name='IX_unsubscribe_campaign_feedback')
    EXEC(N'CREATE INDEX IX_unsubscribe_campaign_feedback
        ON lead_management.unsubscribe_emails(company_id,campaign_id,prospect_id)
        INCLUDE(message_id,feedback_code,feedback_text,feedback_at)
        WHERE campaign_id IS NOT NULL');

COMMIT TRANSACTION;
