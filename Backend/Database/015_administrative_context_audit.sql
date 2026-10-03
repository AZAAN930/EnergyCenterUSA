SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID('auth.tenant_context_audit', 'U') IS NULL
BEGIN
    CREATE TABLE auth.tenant_context_audit
    (
        id bigint IDENTITY(1,1) NOT NULL,
        company_id uniqueidentifier NOT NULL,
        actor_user_id uniqueidentifier NOT NULL,
        action varchar(40) NOT NULL,
        ip_address varchar(64) NULL,
        user_agent nvarchar(500) NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_tenant_context_audit_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_tenant_context_audit PRIMARY KEY(id),
        CONSTRAINT FK_tenant_context_audit_company FOREIGN KEY(company_id)
            REFERENCES auth.companies(id),
        CONSTRAINT FK_tenant_context_audit_actor FOREIGN KEY(actor_user_id)
            REFERENCES auth.users(id),
        CONSTRAINT CK_tenant_context_audit_action CHECK(action IN ('context_entered'))
    );
    CREATE INDEX IX_tenant_context_audit_company_created
        ON auth.tenant_context_audit(company_id,created_at DESC)
        INCLUDE(actor_user_id,action);
END;

COMMIT;
