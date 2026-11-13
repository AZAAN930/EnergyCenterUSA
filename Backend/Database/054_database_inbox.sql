SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID(N'lead_management.inbox_messages',N'U') IS NULL
BEGIN
    CREATE TABLE lead_management.inbox_messages (
        id bigint IDENTITY PRIMARY KEY,
        company_id uniqueidentifier NOT NULL,
        mailbox_id uniqueidentifier NOT NULL,
        folder varchar(8) NOT NULL,
        uid_validity bigint NULL,
        provider_uid bigint NULL,
        message_id nvarchar(998) COLLATE Latin1_General_100_BIN2 NULL,
        thread_key binary(32) NOT NULL,
        content_json nvarchar(max) NOT NULL,
        received_at datetimeoffset NOT NULL,
        is_read bit NOT NULL,
        read_pending bit NOT NULL DEFAULT 0,
        is_deleted bit NOT NULL DEFAULT 0,
        delivery_status varchar(12) NOT NULL,
        client_request_id uniqueidentifier NULL,
        reply_to_id bigint NULL,
        updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
        CONSTRAINT FK_inbox_mailbox FOREIGN KEY(company_id,mailbox_id) REFERENCES app_config.mailpool_mailboxes(company_id,id),
        CONSTRAINT CK_inbox_folder CHECK(folder IN ('inbox','sent')),
        CONSTRAINT CK_inbox_content CHECK(ISJSON(content_json)=1),
        CONSTRAINT CK_inbox_status CHECK(delivery_status IN ('received','sending','sent','failed','unknown')),
        CONSTRAINT CK_inbox_uid CHECK((provider_uid IS NULL AND uid_validity IS NULL)
            OR (provider_uid BETWEEN 1 AND 4294967295 AND uid_validity BETWEEN 1 AND 4294967295))
    );
    CREATE UNIQUE INDEX UX_inbox_provider ON lead_management.inbox_messages(company_id,mailbox_id,folder,uid_validity,provider_uid)
        WHERE provider_uid IS NOT NULL;
    CREATE UNIQUE INDEX UX_inbox_request ON lead_management.inbox_messages(company_id,mailbox_id,client_request_id)
        WHERE client_request_id IS NOT NULL;
    CREATE INDEX IX_inbox_list ON lead_management.inbox_messages(company_id,folder,is_deleted,received_at DESC,id DESC)
        INCLUDE(mailbox_id,is_read,delivery_status);
    CREATE INDEX IX_inbox_thread ON lead_management.inbox_messages(company_id,mailbox_id,thread_key,received_at,id);
    CREATE INDEX IX_inbox_pending ON lead_management.inbox_messages(company_id,mailbox_id,folder,read_pending)
        INCLUDE(uid_validity,provider_uid);
END;

IF COL_LENGTH(N'lead_management.inbox_messages',N'sender') IS NULL
BEGIN
    ALTER TABLE lead_management.inbox_messages ADD
        sender AS CONVERT(nvarchar(998),JSON_VALUE(content_json,'$.From')) PERSISTED,
        subject AS CONVERT(nvarchar(998),JSON_VALUE(content_json,'$.Subject')) PERSISTED,
        preview AS CONVERT(nvarchar(240),JSON_VALUE(content_json,'$.Preview')) PERSISTED,
        has_attachments AS CONVERT(bit,CASE JSON_VALUE(content_json,'$.HasAttachments') WHEN 'true' THEN 1 ELSE 0 END) PERSISTED,
        is_delivery_failure AS CONVERT(bit,CASE JSON_VALUE(content_json,'$.IsDeliveryFailure') WHEN 'true' THEN 1 ELSE 0 END) PERSISTED,
        failed_recipient AS CONVERT(varchar(320),JSON_VALUE(content_json,'$.FailedRecipient')) PERSISTED,
        failure_reason AS CONVERT(nvarchar(500),JSON_VALUE(content_json,'$.FailureReason')) PERSISTED,
        is_permanent_failure AS CONVERT(bit,CASE JSON_VALUE(content_json,'$.IsPermanentFailure') WHEN 'true' THEN 1 ELSE 0 END) PERSISTED;
END;

IF COL_LENGTH(N'lead_management.inbox_messages',N'message_key') IS NULL
BEGIN
    ALTER TABLE lead_management.inbox_messages ADD
        message_key AS CONVERT(binary(32),HASHBYTES('SHA2_256',message_id)) PERSISTED,
        parent_key AS CONVERT(binary(32),HASHBYTES('SHA2_256',CONVERT(nvarchar(998),JSON_VALUE(content_json,'$.InReplyTo')))) PERSISTED;
    CREATE INDEX IX_inbox_message_key ON lead_management.inbox_messages(company_id,mailbox_id,message_key) INCLUDE(thread_key);
    CREATE INDEX IX_inbox_parent_key ON lead_management.inbox_messages(company_id,mailbox_id,parent_key) INCLUDE(thread_key);
END;

IF OBJECT_ID(N'lead_management.inbox_folder_sync',N'U') IS NULL
BEGIN
    CREATE TABLE lead_management.inbox_folder_sync (
        company_id uniqueidentifier NOT NULL,
        mailbox_id uniqueidentifier NOT NULL,
        folder varchar(8) NOT NULL,
        folder_path nvarchar(512) NULL,
        source_key binary(32) NULL,
        uid_validity bigint NULL,
        last_uid bigint NOT NULL DEFAULT 0,
        backfill_before_uid bigint NULL,
        initial_sync_complete bit NOT NULL DEFAULT 0,
        last_synced_at datetimeoffset NULL,
        last_reconciled_at datetimeoffset NULL,
        next_attempt_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
        failure_count int NOT NULL DEFAULT 0,
        last_error nvarchar(500) NULL,
        lease_token uniqueidentifier NULL,
        lease_until datetimeoffset NULL,
        CONSTRAINT PK_inbox_folder_sync PRIMARY KEY(company_id,mailbox_id,folder),
        CONSTRAINT FK_inbox_sync_mailbox FOREIGN KEY(company_id,mailbox_id) REFERENCES app_config.mailpool_mailboxes(company_id,id),
        CONSTRAINT CK_inbox_sync_folder CHECK(folder IN ('inbox','sent'))
    );
END;

IF COL_LENGTH(N'lead_management.inbox_folder_sync',N'source_key') IS NULL
    ALTER TABLE lead_management.inbox_folder_sync ADD source_key binary(32) NULL;

COMMIT;
