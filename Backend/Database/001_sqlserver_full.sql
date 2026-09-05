SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF SCHEMA_ID('auth') IS NULL EXEC('CREATE SCHEMA auth');
IF SCHEMA_ID('lead_management') IS NULL EXEC('CREATE SCHEMA lead_management');
IF SCHEMA_ID('app_config') IS NULL EXEC('CREATE SCHEMA app_config');

CREATE TABLE auth.roles(id smallint IDENTITY(1,1) PRIMARY KEY,code varchar(50) NOT NULL UNIQUE,name varchar(100) NOT NULL UNIQUE,description nvarchar(max),is_system bit NOT NULL DEFAULT 1,created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME());
CREATE TABLE auth.users(id uniqueidentifier NOT NULL DEFAULT NEWSEQUENTIALID() PRIMARY KEY,email varchar(320) NOT NULL UNIQUE,password_hash varchar(200) NOT NULL,full_name nvarchar(200) NOT NULL,is_active bit NOT NULL DEFAULT 1,must_change_password bit NOT NULL DEFAULT 1,failed_login_attempts int NOT NULL DEFAULT 0,locked_until datetimeoffset NULL,last_login_at datetimeoffset NULL,password_changed_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),username varchar(100) NOT NULL UNIQUE,CONSTRAINT CK_users_failed CHECK(failed_login_attempts>=0));
CREATE TABLE auth.modules(code varchar(50) PRIMARY KEY,name varchar(100) NOT NULL UNIQUE,sort_order smallint NOT NULL);
CREATE TABLE auth.user_roles(user_id uniqueidentifier NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,role_id smallint NOT NULL REFERENCES auth.roles(id),assigned_by uniqueidentifier NULL REFERENCES auth.users(id),assigned_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),PRIMARY KEY(user_id,role_id));
CREATE TABLE auth.user_modules(user_id uniqueidentifier NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,module_code varchar(50) NOT NULL REFERENCES auth.modules(code),assigned_by uniqueidentifier NULL REFERENCES auth.users(id),assigned_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),PRIMARY KEY(user_id,module_code));
CREATE TABLE app_config.background_services(code varchar(50) PRIMARY KEY,name varchar(100) NOT NULL,webhook_url nvarchar(2048) NOT NULL,updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),updated_by uniqueidentifier NULL REFERENCES auth.users(id),CONSTRAINT CK_background_url CHECK(LEN(webhook_url) BETWEEN 1 AND 2048));

CREATE TABLE lead_management.prospects(id bigint IDENTITY(123,1) PRIMARY KEY,display_id AS ('EC-'+CONVERT(varchar(20),id)) PERSISTED,name nvarchar(200) NOT NULL,type nvarchar(100) NOT NULL,phone varchar(30),email varchar(320),address nvarchar(max),zipcode varchar(10),status nvarchar(100) NOT NULL DEFAULT 'Queued',created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),email_subject nvarchar(max),email_body nvarchar(max));
CREATE UNIQUE INDEX UX_prospects_display_id ON lead_management.prospects(display_id);
CREATE TABLE lead_management.live_feed(id bigint NOT NULL PRIMARY KEY,display_id AS ('EC-'+CONVERT(varchar(20),id)) PERSISTED,name nvarchar(200) NOT NULL,type nvarchar(100) NOT NULL,phone varchar(30),email varchar(320),address nvarchar(max),zipcode varchar(10),status nvarchar(30) NOT NULL DEFAULT 'Pending',opened_at datetimeoffset NULL,created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),email_subject nvarchar(max),email_body nvarchar(max),updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),CONSTRAINT CK_live_feed_status CHECK(status IN('Completed','Pending','In progress','Email Opened')));
CREATE UNIQUE INDEX UX_live_feed_display_id ON lead_management.live_feed(display_id);
CREATE TABLE lead_management.activity_logs(id bigint IDENTITY(1,1) PRIMARY KEY,event_type varchar(64) NOT NULL,source varchar(32) NOT NULL,prospect_id bigint NULL,prospect_display_id varchar(64),prospect_name nvarchar(200),old_status nvarchar(100),new_status nvarchar(100),message nvarchar(max) NOT NULL,actor nvarchar(200) NOT NULL DEFAULT 'System',metadata nvarchar(max) NOT NULL DEFAULT '{}',dedupe_key nvarchar(450) NULL,created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),CONSTRAINT CK_activity_metadata_json CHECK(ISJSON(metadata)=1));
CREATE UNIQUE INDEX UX_activity_dedupe ON lead_management.activity_logs(dedupe_key) WHERE dedupe_key IS NOT NULL;
CREATE TABLE lead_management.realtime_events(id bigint IDENTITY(1,1) PRIMARY KEY,event_type varchar(40) NOT NULL,record_id bigint NOT NULL,created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),processed_at datetimeoffset NULL);

CREATE INDEX IX_prospects_created ON lead_management.prospects(created_at DESC,id DESC); CREATE INDEX IX_prospects_status ON lead_management.prospects(status,created_at DESC); CREATE INDEX IX_prospects_type ON lead_management.prospects(type,created_at DESC,id DESC); CREATE INDEX IX_prospects_updated ON lead_management.prospects(updated_at DESC,id DESC);
CREATE INDEX IX_live_feed_opened ON lead_management.live_feed(opened_at DESC,id DESC); CREATE INDEX IX_live_feed_created ON lead_management.live_feed(created_at DESC,id DESC); CREATE INDEX IX_live_feed_status ON lead_management.live_feed(status,created_at DESC);
CREATE INDEX IX_activity_created ON lead_management.activity_logs(created_at DESC,id DESC); CREATE INDEX IX_activity_source ON lead_management.activity_logs(source,created_at DESC); CREATE INDEX IX_activity_event ON lead_management.activity_logs(event_type,created_at DESC); CREATE INDEX IX_realtime_pending ON lead_management.realtime_events(processed_at,id) INCLUDE(event_type,record_id);

COMMIT;
GO
CREATE TRIGGER lead_management.trg_prospects_changes ON lead_management.prospects AFTER INSERT,UPDATE AS
BEGIN SET NOCOUNT ON; DECLARE @actor nvarchar(200)=COALESCE(CONVERT(nvarchar(200),SESSION_CONTEXT(N'app.actor')),'Scraper / Database');
INSERT lead_management.activity_logs(event_type,source,prospect_id,prospect_display_id,prospect_name,old_status,new_status,message,actor,metadata)
SELECT CASE WHEN d.id IS NULL THEN 'prospect_created' ELSE 'prospect_status_changed' END,'Prospects',i.id,i.display_id,i.name,d.status,i.status,i.display_id+' ('+i.name+') '+CASE WHEN d.id IS NULL THEN 'was added to Prospects with status '+i.status+'.' ELSE 'changed status from '+d.status+' to '+i.status+'.' END,@actor,(SELECT CASE WHEN d.id IS NULL THEN 'INSERT' ELSE 'UPDATE' END operation,i.type,i.zipcode FOR JSON PATH,WITHOUT_ARRAY_WRAPPER)
FROM inserted i LEFT JOIN deleted d ON d.id=i.id WHERE d.id IS NULL OR ISNULL(d.status,'')<>ISNULL(i.status,'');
INSERT lead_management.realtime_events(event_type,record_id) SELECT 'ProspectCreated',i.id FROM inserted i LEFT JOIN deleted d ON d.id=i.id WHERE d.id IS NULL; END;
GO
CREATE TRIGGER lead_management.trg_live_feed_changes ON lead_management.live_feed AFTER INSERT,UPDATE AS
BEGIN SET NOCOUNT ON; DECLARE @actor nvarchar(200)=COALESCE(CONVERT(nvarchar(200),SESSION_CONTEXT(N'app.actor')),'Live Feed process');
INSERT lead_management.activity_logs(event_type,source,prospect_id,prospect_display_id,prospect_name,old_status,new_status,message,actor,metadata)
SELECT CASE WHEN d.id IS NULL THEN 'live_feed_created' ELSE 'live_feed_updated' END,'Live Feed',i.id,i.display_id,i.name,d.status,i.status,i.display_id+' ('+i.name+') '+CASE WHEN d.id IS NULL THEN 'entered Live Feed with status '+i.status+'.' ELSE 'was updated in Live Feed with status '+i.status+'.' END,@actor,(SELECT CASE WHEN d.id IS NULL THEN 'INSERT' ELSE 'UPDATE' END operation,i.opened_at openedAt FOR JSON PATH,WITHOUT_ARRAY_WRAPPER)
FROM inserted i LEFT JOIN deleted d ON d.id=i.id WHERE d.id IS NULL OR ISNULL(d.status,'')<>ISNULL(i.status,'') OR ISNULL(d.opened_at,'1900-01-01')<>ISNULL(i.opened_at,'1900-01-01');
INSERT lead_management.realtime_events(event_type,record_id) SELECT CASE WHEN d.id IS NULL THEN 'LiveFeedRecordCreated' ELSE 'LiveFeedRecordUpdated' END,i.id FROM inserted i LEFT JOIN deleted d ON d.id=i.id; END;
GO
