SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID('lead_management.notifications','U') IS NULL
BEGIN
    CREATE TABLE lead_management.notifications
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        dedupe_key varchar(200) NOT NULL,
        kind varchar(64) NOT NULL,
        title nvarchar(200) NOT NULL,
        message nvarchar(1000) NOT NULL,
        prospect_id bigint NULL,
        campaign_id bigint NULL,
        metadata nvarchar(max) NOT NULL CONSTRAINT DF_notifications_metadata DEFAULT N'{}',
        created_at datetimeoffset NOT NULL CONSTRAINT DF_notifications_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_notifications PRIMARY KEY(id),
        CONSTRAINT UQ_notifications_company_id UNIQUE(company_id,id),
        CONSTRAINT UQ_notifications_dedupe UNIQUE(company_id,dedupe_key),
        CONSTRAINT FK_notifications_company FOREIGN KEY(company_id) REFERENCES auth.companies(id),
        CONSTRAINT CK_notifications_kind CHECK(LEN(kind) BETWEEN 3 AND 64 AND kind=LOWER(LTRIM(RTRIM(kind)))),
        CONSTRAINT CK_notifications_metadata CHECK(ISJSON(metadata)=1)
    );
    CREATE INDEX IX_notifications_company_created
        ON lead_management.notifications(company_id,created_at DESC,id DESC)
        INCLUDE(kind,title,prospect_id,campaign_id);
END;

IF OBJECT_ID('lead_management.notification_recipients','U') IS NULL
BEGIN
    CREATE TABLE lead_management.notification_recipients
    (
        company_id uniqueidentifier NOT NULL,
        notification_id bigint NOT NULL,
        user_id uniqueidentifier NOT NULL,
        read_at datetimeoffset NULL,
        dismissed_at datetimeoffset NULL,
        created_at datetimeoffset NOT NULL CONSTRAINT DF_notification_recipients_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_notification_recipients PRIMARY KEY(notification_id,user_id),
        CONSTRAINT FK_notification_recipients_notification FOREIGN KEY(company_id,notification_id)
            REFERENCES lead_management.notifications(company_id,id) ON DELETE CASCADE,
        CONSTRAINT FK_notification_recipients_user FOREIGN KEY(user_id) REFERENCES auth.users(id),
        CONSTRAINT CK_notification_recipients_state CHECK(dismissed_at IS NULL OR read_at IS NOT NULL)
    );
    CREATE INDEX IX_notification_recipients_user_feed
        ON lead_management.notification_recipients(company_id,user_id,dismissed_at,notification_id DESC)
        INCLUDE(read_at);
    CREATE INDEX IX_notification_recipients_user_unread
        ON lead_management.notification_recipients(company_id,user_id,read_at,notification_id DESC)
        WHERE dismissed_at IS NULL;
END;

COMMIT TRANSACTION;
