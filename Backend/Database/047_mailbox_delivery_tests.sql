SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRY
BEGIN TRANSACTION;

IF OBJECT_ID('lead_management.mailbox_test_runs', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.mailbox_test_runs
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        mailbox_id uniqueidentifier NULL,
        mailbox_email varchar(320) NOT NULL,
        created_by uniqueidentifier NOT NULL,
        subject nvarchar(500) NOT NULL,
        body nvarchar(max) NOT NULL,
        tracked_url nvarchar(2048) NULL,
        link_label nvarchar(200) NULL,
        status varchar(20) NOT NULL CONSTRAINT DF_mailbox_test_runs_status DEFAULT 'queued',
        created_at datetimeoffset NOT NULL CONSTRAINT DF_mailbox_test_runs_created DEFAULT SYSUTCDATETIME(),
        completed_at datetimeoffset NULL,
        CONSTRAINT PK_mailbox_test_runs PRIMARY KEY(id),
        CONSTRAINT FK_mailbox_test_runs_company FOREIGN KEY(company_id) REFERENCES auth.companies(id),
        CONSTRAINT FK_mailbox_test_runs_mailbox FOREIGN KEY(mailbox_id) REFERENCES app_config.mailpool_mailboxes(id) ON DELETE SET NULL,
        CONSTRAINT FK_mailbox_test_runs_created_by FOREIGN KEY(created_by) REFERENCES auth.users(id),
        CONSTRAINT CK_mailbox_test_runs_status CHECK(status IN ('queued','running','completed'))
    );

    CREATE INDEX IX_mailbox_test_runs_mailbox_created
        ON lead_management.mailbox_test_runs(mailbox_id,created_at DESC)
        INCLUDE(status,company_id,mailbox_email);
END;

IF OBJECT_ID('lead_management.mailbox_test_messages', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.mailbox_test_messages
    (
        id bigint IDENTITY(1,1) NOT NULL,
        run_id bigint NOT NULL,
        company_id uniqueidentifier NOT NULL,
        recipient_email varchar(320) NOT NULL,
        status varchar(20) NOT NULL CONSTRAINT DF_mailbox_test_messages_status DEFAULT 'pending',
        provider_message_id nvarchar(255) NULL,
        tracking_token uniqueidentifier NOT NULL,
        attempt_count smallint NOT NULL CONSTRAINT DF_mailbox_test_messages_attempt DEFAULT 0,
        lease_token uniqueidentifier NULL,
        lease_until datetimeoffset NULL,
        sent_at datetimeoffset NULL,
        failed_at datetimeoffset NULL,
        replied_at datetimeoffset NULL,
        bounced_at datetimeoffset NULL,
        unsubscribed_at datetimeoffset NULL,
        first_opened_at datetimeoffset NULL,
        first_clicked_at datetimeoffset NULL,
        accepted_click_count int NOT NULL CONSTRAINT DF_mailbox_test_messages_clicks DEFAULT 0,
        automated_request_count int NOT NULL CONSTRAINT DF_mailbox_test_messages_automated DEFAULT 0,
        uncertain_request_count int NOT NULL CONSTRAINT DF_mailbox_test_messages_uncertain DEFAULT 0,
        error_message nvarchar(1000) NULL,
        created_at datetimeoffset NOT NULL CONSTRAINT DF_mailbox_test_messages_created DEFAULT SYSUTCDATETIME(),
        updated_at datetimeoffset NOT NULL CONSTRAINT DF_mailbox_test_messages_updated DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_mailbox_test_messages PRIMARY KEY(id),
        CONSTRAINT FK_mailbox_test_messages_run FOREIGN KEY(run_id) REFERENCES lead_management.mailbox_test_runs(id) ON DELETE CASCADE,
        CONSTRAINT FK_mailbox_test_messages_company FOREIGN KEY(company_id) REFERENCES auth.companies(id),
        CONSTRAINT CK_mailbox_test_messages_status CHECK(status IN ('pending','processing','sent','failed','replied','bounced','unsubscribed'))
    );

    CREATE UNIQUE INDEX UX_mailbox_test_messages_tracking_token
        ON lead_management.mailbox_test_messages(tracking_token);
    CREATE UNIQUE INDEX UX_mailbox_test_messages_provider_message_id
        ON lead_management.mailbox_test_messages(provider_message_id)
        WHERE provider_message_id IS NOT NULL;
    CREATE INDEX IX_mailbox_test_messages_due
        ON lead_management.mailbox_test_messages(status,lease_until,id)
        INCLUDE(run_id,attempt_count);
    CREATE UNIQUE INDEX UX_mailbox_test_messages_run_id
        ON lead_management.mailbox_test_messages(run_id,id)
        INCLUDE(status,sent_at,replied_at,bounced_at,unsubscribed_at);
END;

IF COL_LENGTH('lead_management.mailbox_test_messages','first_opened_at') IS NULL
BEGIN
    ALTER TABLE lead_management.mailbox_test_messages ADD
        first_opened_at datetimeoffset NULL,
        first_clicked_at datetimeoffset NULL,
        accepted_click_count int NOT NULL CONSTRAINT DF_mailbox_test_messages_clicks DEFAULT 0,
        automated_request_count int NOT NULL CONSTRAINT DF_mailbox_test_messages_automated DEFAULT 0,
        uncertain_request_count int NOT NULL CONSTRAINT DF_mailbox_test_messages_uncertain DEFAULT 0;
END;

IF OBJECT_ID('lead_management.mailbox_test_tracking_requests', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.mailbox_test_tracking_requests
    (
        id bigint IDENTITY(1,1) NOT NULL,
        run_id bigint NOT NULL,
        message_id bigint NOT NULL,
        event_type varchar(10) NOT NULL,
        occurred_at datetimeoffset NOT NULL CONSTRAINT DF_mailbox_test_tracking_occurred DEFAULT SYSUTCDATETIME(),
        ip_address varchar(64) NULL,
        user_agent nvarchar(500) NOT NULL CONSTRAINT DF_mailbox_test_tracking_user_agent DEFAULT N'',
        classification varchar(20) NOT NULL,
        classification_reason varchar(50) NOT NULL,
        CONSTRAINT PK_mailbox_test_tracking_requests PRIMARY KEY(id),
        CONSTRAINT FK_mailbox_test_tracking_message FOREIGN KEY(run_id,message_id) REFERENCES lead_management.mailbox_test_messages(run_id,id) ON DELETE CASCADE,
        CONSTRAINT CK_mailbox_test_tracking_event CHECK(event_type IN ('open','click')),
        CONSTRAINT CK_mailbox_test_tracking_classification CHECK(classification IN ('accepted','machine','uncertain'))
    );

    CREATE INDEX IX_mailbox_test_tracking_message
        ON lead_management.mailbox_test_tracking_requests(message_id,event_type,occurred_at DESC)
        INCLUDE(classification,classification_reason);
    CREATE INDEX IX_mailbox_test_tracking_ip
        ON lead_management.mailbox_test_tracking_requests(ip_address,occurred_at DESC)
        INCLUDE(message_id,event_type,classification);
    CREATE INDEX IX_mailbox_test_tracking_run
        ON lead_management.mailbox_test_tracking_requests(run_id,event_type,classification,message_id);
END;

COMMIT;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT>0 ROLLBACK;
    THROW;
END CATCH;
