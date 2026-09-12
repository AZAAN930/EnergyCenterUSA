IF OBJECT_ID('app_config.lead_chat_resource_owners', 'U') IS NULL
BEGIN
    CREATE TABLE app_config.lead_chat_resource_owners(
        resource_type varchar(20) NOT NULL,
        resource_id uniqueidentifier NOT NULL,
        owner_user_id uniqueidentifier NOT NULL,
        created_at datetimeoffset NOT NULL CONSTRAINT DF_lead_chat_resource_owners_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_lead_chat_resource_owners PRIMARY KEY(resource_type, resource_id),
        CONSTRAINT CK_lead_chat_resource_owners_type CHECK(resource_type IN ('conversation', 'job')),
        CONSTRAINT FK_lead_chat_resource_owners_user FOREIGN KEY(owner_user_id) REFERENCES auth.users(id)
    );

    CREATE INDEX IX_lead_chat_resource_owners_user
        ON app_config.lead_chat_resource_owners(owner_user_id, resource_type, created_at DESC);
END;
GO
