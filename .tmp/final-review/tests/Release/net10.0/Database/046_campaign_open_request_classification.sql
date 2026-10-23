SET NOCOUNT ON;

IF OBJECT_ID('lead_management.campaign_tracking_requests', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.campaign_tracking_requests
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        campaign_id bigint NOT NULL,
        message_id bigint NOT NULL,
        occurred_at datetimeoffset NOT NULL CONSTRAINT DF_campaign_tracking_requests_occurred DEFAULT SYSUTCDATETIME(),
        ip_address varchar(64) NULL,
        user_agent nvarchar(500) NOT NULL CONSTRAINT DF_campaign_tracking_requests_user_agent DEFAULT N'',
        classification varchar(20) NOT NULL,
        classification_reason varchar(50) NOT NULL,
        CONSTRAINT PK_campaign_tracking_requests PRIMARY KEY(id),
        CONSTRAINT CK_campaign_tracking_requests_classification CHECK(classification IN ('accepted','machine','uncertain')),
        CONSTRAINT FK_campaign_tracking_requests_message FOREIGN KEY(message_id) REFERENCES lead_management.campaign_messages(id)
    );

    CREATE INDEX IX_campaign_tracking_requests_message
        ON lead_management.campaign_tracking_requests(message_id,occurred_at DESC);
    CREATE INDEX IX_campaign_tracking_requests_ip
        ON lead_management.campaign_tracking_requests(ip_address,occurred_at DESC)
        INCLUDE(message_id,classification);
END;
