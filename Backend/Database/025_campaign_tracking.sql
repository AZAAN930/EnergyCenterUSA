SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('lead_management.campaigns', 'track_opens') IS NULL
    ALTER TABLE lead_management.campaigns ADD
        track_opens bit NOT NULL CONSTRAINT DF_campaigns_track_opens DEFAULT 0,
        track_links bit NOT NULL CONSTRAINT DF_campaigns_track_links DEFAULT 0;

IF COL_LENGTH('lead_management.campaign_messages', 'tracking_token') IS NULL
    ALTER TABLE lead_management.campaign_messages ADD tracking_token uniqueidentifier NULL;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='UX_campaign_messages_tracking_token')
    EXEC(N'CREATE UNIQUE INDEX UX_campaign_messages_tracking_token
        ON lead_management.campaign_messages(tracking_token)
        WHERE tracking_token IS NOT NULL;');

IF OBJECT_ID('lead_management.campaign_tracking_events', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.campaign_tracking_events
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        campaign_id bigint NOT NULL,
        message_id bigint NOT NULL,
        event_type varchar(10) NOT NULL,
        target_url nvarchar(512) NOT NULL CONSTRAINT DF_campaign_tracking_target DEFAULT N'',
        occurred_at datetimeoffset NOT NULL CONSTRAINT DF_campaign_tracking_occurred DEFAULT SYSUTCDATETIME(),
        ip_address varchar(64) NULL,
        user_agent nvarchar(500) NULL,
        CONSTRAINT PK_campaign_tracking_events PRIMARY KEY(id),
        CONSTRAINT CK_campaign_tracking_event_type CHECK(event_type IN ('open','click'))
    );
    EXEC(N'CREATE UNIQUE INDEX UX_campaign_tracking_event
        ON lead_management.campaign_tracking_events(message_id,event_type,target_url);
    CREATE INDEX IX_campaign_tracking_campaign
        ON lead_management.campaign_tracking_events(company_id,campaign_id,event_type,occurred_at DESC);');
END;

COMMIT TRANSACTION;
