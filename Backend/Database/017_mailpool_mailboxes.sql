SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID('app_config.mailpool_mailboxes', 'U') IS NULL
BEGIN
    CREATE TABLE app_config.mailpool_mailboxes
    (
        id uniqueidentifier NOT NULL CONSTRAINT DF_mailpool_mailboxes_id DEFAULT NEWSEQUENTIALID(),
        company_id uniqueidentifier NOT NULL,
        provider varchar(20) NOT NULL CONSTRAINT DF_mailpool_mailboxes_provider DEFAULT 'mailpool',
        email_address varchar(320) NOT NULL,
        sender_name nvarchar(200) NOT NULL,
        imap_host varchar(255) NOT NULL,
        imap_port int NOT NULL,
        imap_security varchar(20) NOT NULL,
        imap_username nvarchar(320) NOT NULL,
        imap_password_encrypted nvarchar(max) NOT NULL,
        smtp_host varchar(255) NOT NULL,
        smtp_port int NOT NULL,
        smtp_security varchar(20) NOT NULL,
        use_imap_credentials bit NOT NULL CONSTRAINT DF_mailpool_mailboxes_shared_credentials DEFAULT 1,
        smtp_username nvarchar(320) NULL,
        smtp_password_encrypted nvarchar(max) NULL,
        status varchar(20) NOT NULL CONSTRAINT DF_mailpool_mailboxes_status DEFAULT 'connected',
        tested_at datetimeoffset NOT NULL,
        created_by uniqueidentifier NOT NULL,
        created_at datetimeoffset NOT NULL CONSTRAINT DF_mailpool_mailboxes_created_at DEFAULT SYSUTCDATETIME(),
        updated_at datetimeoffset NOT NULL CONSTRAINT DF_mailpool_mailboxes_updated_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_mailpool_mailboxes PRIMARY KEY(id),
        CONSTRAINT FK_mailpool_mailboxes_company FOREIGN KEY(company_id) REFERENCES auth.companies(id),
        CONSTRAINT FK_mailpool_mailboxes_created_by FOREIGN KEY(created_by) REFERENCES auth.users(id),
        CONSTRAINT CK_mailpool_mailboxes_provider CHECK(provider='mailpool'),
        CONSTRAINT CK_mailpool_mailboxes_imap_port CHECK(imap_port BETWEEN 1 AND 65535),
        CONSTRAINT CK_mailpool_mailboxes_smtp_port CHECK(smtp_port BETWEEN 1 AND 65535),
        CONSTRAINT CK_mailpool_mailboxes_imap_security CHECK(imap_security IN ('ssl_tls','starttls')),
        CONSTRAINT CK_mailpool_mailboxes_smtp_security CHECK(smtp_security IN ('ssl_tls','starttls')),
        CONSTRAINT CK_mailpool_mailboxes_status CHECK(status IN ('connected','error','disabled')),
        CONSTRAINT CK_mailpool_mailboxes_smtp_credentials CHECK(
            use_imap_credentials=1 OR (smtp_username IS NOT NULL AND smtp_password_encrypted IS NOT NULL)
        )
    );

    CREATE UNIQUE INDEX UX_mailpool_mailboxes_company_email
        ON app_config.mailpool_mailboxes(company_id,email_address);
    CREATE INDEX IX_mailpool_mailboxes_company_status
        ON app_config.mailpool_mailboxes(company_id,status,email_address);
END;

COMMIT TRANSACTION;
