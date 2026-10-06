SET XACT_ABORT ON;
BEGIN TRANSACTION;

-- Composite candidate keys let every campaign foreign key enforce company isolation.
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID('lead_management.prospects')
      AND name = 'UX_prospects_company_id'
)
    CREATE UNIQUE INDEX UX_prospects_company_id
        ON lead_management.prospects(company_id, id);

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID('app_config.mailpool_mailboxes')
      AND name = 'UX_mailpool_mailboxes_company_id'
)
    CREATE UNIQUE INDEX UX_mailpool_mailboxes_company_id
        ON app_config.mailpool_mailboxes(company_id, id);

IF OBJECT_ID('lead_management.campaigns', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.campaigns
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        owner_user_id uniqueidentifier NOT NULL,
        mailbox_id uniqueidentifier NOT NULL,
        name nvarchar(200) NOT NULL,
        status varchar(20) NOT NULL
            CONSTRAINT DF_campaigns_status DEFAULT 'draft',
        audience_type varchar(20) NOT NULL,
        audience_definition nvarchar(max) NOT NULL
            CONSTRAINT DF_campaigns_audience_definition DEFAULT N'{}',
        sending_timezone nvarchar(100) NOT NULL,
        sending_days tinyint NOT NULL
            CONSTRAINT DF_campaigns_sending_days DEFAULT 31,
        sending_start_time time(0) NOT NULL
            CONSTRAINT DF_campaigns_sending_start_time DEFAULT '09:00',
        sending_end_time time(0) NOT NULL
            CONSTRAINT DF_campaigns_sending_end_time DEFAULT '17:00',
        scheduled_at datetimeoffset NULL,
        launched_at datetimeoffset NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_campaigns_created_at DEFAULT SYSUTCDATETIME(),
        updated_at datetimeoffset NOT NULL
            CONSTRAINT DF_campaigns_updated_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_campaigns PRIMARY KEY(id),
        CONSTRAINT UQ_campaigns_company_id UNIQUE(company_id, id),
        CONSTRAINT FK_campaigns_company FOREIGN KEY(company_id)
            REFERENCES auth.companies(id),
        CONSTRAINT FK_campaigns_owner FOREIGN KEY(owner_user_id)
            REFERENCES auth.users(id),
        CONSTRAINT FK_campaigns_mailbox FOREIGN KEY(company_id, mailbox_id)
            REFERENCES app_config.mailpool_mailboxes(company_id, id),
        CONSTRAINT CK_campaigns_name CHECK(LEN(LTRIM(RTRIM(name))) BETWEEN 1 AND 200),
        CONSTRAINT CK_campaigns_status CHECK(status IN (
            'draft', 'scheduled', 'running', 'paused', 'completed', 'cancelled'
        )),
        CONSTRAINT CK_campaigns_audience_type CHECK(audience_type IN (
            'all_eligible', 'category', 'custom'
        )),
        CONSTRAINT CK_campaigns_audience_definition CHECK(ISJSON(audience_definition) = 1),
        CONSTRAINT CK_campaigns_sending_days CHECK(sending_days BETWEEN 1 AND 127),
        CONSTRAINT CK_campaigns_sending_window CHECK(sending_start_time < sending_end_time),
        CONSTRAINT CK_campaigns_schedule CHECK(
            status NOT IN ('scheduled', 'running') OR scheduled_at IS NOT NULL
        ),
        CONSTRAINT CK_campaigns_launch CHECK(
            status IN ('draft', 'scheduled') OR launched_at IS NOT NULL
        )
    );

    CREATE INDEX IX_campaigns_company_status
        ON lead_management.campaigns(company_id, status, updated_at DESC, id DESC)
        INCLUDE(owner_user_id, name, scheduled_at);
END;

IF OBJECT_ID('lead_management.campaign_steps', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.campaign_steps
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        campaign_id bigint NOT NULL,
        position tinyint NOT NULL,
        delay_minutes int NOT NULL
            CONSTRAINT DF_campaign_steps_delay_minutes DEFAULT 0,
        subject nvarchar(500) NOT NULL,
        html_body nvarchar(max) NOT NULL,
        plain_text_body nvarchar(max) NOT NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_campaign_steps_created_at DEFAULT SYSUTCDATETIME(),
        updated_at datetimeoffset NOT NULL
            CONSTRAINT DF_campaign_steps_updated_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_campaign_steps PRIMARY KEY(id),
        CONSTRAINT UQ_campaign_steps_company_campaign_id UNIQUE(company_id, campaign_id, id),
        CONSTRAINT UQ_campaign_steps_position UNIQUE(campaign_id, position),
        CONSTRAINT FK_campaign_steps_campaign FOREIGN KEY(company_id, campaign_id)
            REFERENCES lead_management.campaigns(company_id, id),
        CONSTRAINT CK_campaign_steps_position CHECK(position BETWEEN 1 AND 5),
        CONSTRAINT CK_campaign_steps_delay CHECK(delay_minutes BETWEEN 0 AND 129600),
        CONSTRAINT CK_campaign_steps_subject CHECK(LEN(LTRIM(RTRIM(subject))) BETWEEN 1 AND 500),
        CONSTRAINT CK_campaign_steps_html CHECK(LEN(LTRIM(RTRIM(html_body))) > 0),
        CONSTRAINT CK_campaign_steps_plain_text CHECK(LEN(LTRIM(RTRIM(plain_text_body))) > 0)
    );
END;

IF OBJECT_ID('lead_management.campaign_enrollments', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.campaign_enrollments
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        campaign_id bigint NOT NULL,
        prospect_id bigint NOT NULL,
        status varchar(20) NOT NULL
            CONSTRAINT DF_campaign_enrollments_status DEFAULT 'active',
        current_step tinyint NOT NULL
            CONSTRAINT DF_campaign_enrollments_current_step DEFAULT 0,
        next_send_at datetimeoffset NULL,
        stop_reason nvarchar(500) NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_campaign_enrollments_created_at DEFAULT SYSUTCDATETIME(),
        completed_at datetimeoffset NULL,
        CONSTRAINT PK_campaign_enrollments PRIMARY KEY(id),
        CONSTRAINT UQ_campaign_enrollments_company_campaign_id
            UNIQUE(company_id, campaign_id, id),
        CONSTRAINT UQ_campaign_enrollments_campaign_prospect
            UNIQUE(campaign_id, prospect_id),
        CONSTRAINT FK_campaign_enrollments_campaign FOREIGN KEY(company_id, campaign_id)
            REFERENCES lead_management.campaigns(company_id, id),
        CONSTRAINT FK_campaign_enrollments_prospect FOREIGN KEY(company_id, prospect_id)
            REFERENCES lead_management.prospects(company_id, id),
        CONSTRAINT CK_campaign_enrollments_status CHECK(status IN (
            'active', 'completed', 'replied', 'unsubscribed', 'bounced',
            'converted', 'removed', 'failed', 'cancelled'
        )),
        CONSTRAINT CK_campaign_enrollments_current_step CHECK(current_step BETWEEN 0 AND 5),
        CONSTRAINT CK_campaign_enrollments_completion CHECK(
            (status = 'active' AND completed_at IS NULL)
            OR (status <> 'active' AND completed_at IS NOT NULL)
        )
    );

    CREATE UNIQUE INDEX UX_campaign_enrollments_company_prospect_active
        ON lead_management.campaign_enrollments(company_id, prospect_id)
        WHERE status = 'active';

    CREATE INDEX IX_campaign_enrollments_due
        ON lead_management.campaign_enrollments(company_id, status, next_send_at, id)
        INCLUDE(campaign_id, prospect_id, current_step);

    CREATE INDEX IX_campaign_enrollments_prospect
        ON lead_management.campaign_enrollments(company_id, prospect_id, created_at DESC)
        INCLUDE(campaign_id, status);
END;

IF OBJECT_ID('lead_management.campaign_messages', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.campaign_messages
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        campaign_id bigint NOT NULL,
        enrollment_id bigint NOT NULL,
        step_id bigint NOT NULL,
        status varchar(20) NOT NULL
            CONSTRAINT DF_campaign_messages_status DEFAULT 'pending',
        scheduled_at datetimeoffset NOT NULL,
        provider_message_id nvarchar(255) NULL,
        attempt_count smallint NOT NULL
            CONSTRAINT DF_campaign_messages_attempt_count DEFAULT 0,
        lease_token uniqueidentifier NULL,
        lease_until datetimeoffset NULL,
        sent_at datetimeoffset NULL,
        failed_at datetimeoffset NULL,
        error_message nvarchar(1000) NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_campaign_messages_created_at DEFAULT SYSUTCDATETIME(),
        updated_at datetimeoffset NOT NULL
            CONSTRAINT DF_campaign_messages_updated_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_campaign_messages PRIMARY KEY(id),
        CONSTRAINT UQ_campaign_messages_enrollment_step UNIQUE(enrollment_id, step_id),
        CONSTRAINT FK_campaign_messages_campaign FOREIGN KEY(company_id, campaign_id)
            REFERENCES lead_management.campaigns(company_id, id),
        CONSTRAINT FK_campaign_messages_enrollment
            FOREIGN KEY(company_id, campaign_id, enrollment_id)
            REFERENCES lead_management.campaign_enrollments(company_id, campaign_id, id),
        CONSTRAINT FK_campaign_messages_step
            FOREIGN KEY(company_id, campaign_id, step_id)
            REFERENCES lead_management.campaign_steps(company_id, campaign_id, id),
        CONSTRAINT CK_campaign_messages_status CHECK(status IN (
            'pending', 'processing', 'sent', 'failed', 'bounced', 'cancelled'
        )),
        CONSTRAINT CK_campaign_messages_attempt_count CHECK(attempt_count BETWEEN 0 AND 20),
        CONSTRAINT CK_campaign_messages_lease CHECK(
            (lease_token IS NULL AND lease_until IS NULL)
            OR (lease_token IS NOT NULL AND lease_until IS NOT NULL)
        ),
        CONSTRAINT CK_campaign_messages_sent CHECK(
            status <> 'sent' OR sent_at IS NOT NULL
        ),
        CONSTRAINT CK_campaign_messages_failed CHECK(
            status NOT IN ('failed', 'bounced') OR failed_at IS NOT NULL
        )
    );

    CREATE INDEX IX_campaign_messages_due
        ON lead_management.campaign_messages(company_id, status, scheduled_at, lease_until, id)
        INCLUDE(campaign_id, enrollment_id, step_id, attempt_count);

    CREATE INDEX IX_campaign_messages_campaign
        ON lead_management.campaign_messages(company_id, campaign_id, created_at DESC, id DESC)
        INCLUDE(status, enrollment_id, step_id, sent_at);

    CREATE UNIQUE INDEX UX_campaign_messages_provider_message
        ON lead_management.campaign_messages(company_id, provider_message_id)
        WHERE provider_message_id IS NOT NULL;
END;

COMMIT TRANSACTION;
