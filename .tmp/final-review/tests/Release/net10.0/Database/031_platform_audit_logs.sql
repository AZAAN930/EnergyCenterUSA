SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID('auth.platform_audit_logs','U') IS NULL
BEGIN
 CREATE TABLE auth.platform_audit_logs(id bigint IDENTITY(1,1) NOT NULL CONSTRAINT PK_platform_audit_logs PRIMARY KEY,company_id uniqueidentifier NOT NULL,actor_user_id uniqueidentifier NOT NULL,actor nvarchar(200) NOT NULL,action varchar(32) NOT NULL,target nvarchar(500) NOT NULL,http_method varchar(10) NOT NULL,status_code int NOT NULL,severity varchar(16) NOT NULL,ip_address varchar(64) NULL,user_agent nvarchar(500) NULL,created_at datetimeoffset NOT NULL CONSTRAINT DF_platform_audit_logs_created_at DEFAULT SYSUTCDATETIME(),CONSTRAINT FK_platform_audit_logs_company FOREIGN KEY(company_id) REFERENCES auth.companies(id),CONSTRAINT FK_platform_audit_logs_actor FOREIGN KEY(actor_user_id) REFERENCES auth.users(id),CONSTRAINT CK_platform_audit_logs_severity CHECK(severity IN('info','warning','critical')));
 CREATE INDEX IX_platform_audit_logs_company_created ON auth.platform_audit_logs(company_id,created_at DESC,id DESC);
 CREATE INDEX IX_platform_audit_logs_actor_created ON auth.platform_audit_logs(actor_user_id,created_at DESC,id DESC);
END;
COMMIT TRANSACTION;
