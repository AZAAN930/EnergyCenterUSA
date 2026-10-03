SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET QUOTED_IDENTIFIER ON;
SET NUMERIC_ROUNDABORT OFF;
BEGIN TRANSACTION;

DECLARE @company_id uniqueidentifier = (
    SELECT id FROM auth.companies WHERE slug = 'energy-center-usa'
);
IF @company_id IS NULL
    THROW 51020, 'Migration 014 requires the energy-center-usa company from migration 013.', 1;

DECLARE @bootstrap_user_id uniqueidentifier = (
    SELECT TOP (1) ur.user_id
    FROM auth.user_roles ur
    INNER JOIN auth.roles r ON r.id = ur.role_id
    WHERE r.code = 'super_admin'
    ORDER BY ur.assigned_at, ur.user_id
);

;WITH ranked_roles AS
(
    SELECT
        u.id AS user_id,
        MAX(CASE r.code
            WHEN 'admin' THEN 4 WHEN 'manager' THEN 3
            WHEN 'agent' THEN 2 WHEN 'viewer' THEN 1 ELSE 0
        END) AS role_rank,
        u.is_active
    FROM auth.users u
    LEFT JOIN auth.user_roles ur ON ur.user_id = u.id
    LEFT JOIN auth.roles r ON r.id = ur.role_id
    WHERE NOT EXISTS (
        SELECT 1
        FROM auth.user_roles platform_ur
        INNER JOIN auth.roles platform_role ON platform_role.id = platform_ur.role_id
        WHERE platform_ur.user_id = u.id AND platform_role.code = 'super_admin'
    )
    GROUP BY u.id, u.is_active
)
INSERT INTO auth.company_memberships(company_id, user_id, role, status, created_by)
SELECT
    @company_id,
    ranked.user_id,
    CASE ranked.role_rank
        WHEN 4 THEN 'company_admin' WHEN 3 THEN 'manager'
        WHEN 2 THEN 'agent' ELSE 'viewer'
    END,
    CASE WHEN ranked.is_active = 1 THEN 'active' ELSE 'suspended' END,
    @bootstrap_user_id
FROM ranked_roles ranked
WHERE NOT EXISTS (
    SELECT 1 FROM auth.company_memberships membership
    WHERE membership.company_id = @company_id
      AND membership.user_id = ranked.user_id
);

DECLARE @fallback_owner_id uniqueidentifier = (
    SELECT TOP (1) user_id
    FROM auth.company_memberships
    WHERE company_id = @company_id AND status = 'active'
    ORDER BY CASE role
        WHEN 'company_admin' THEN 1 WHEN 'manager' THEN 2
        WHEN 'agent' THEN 3 ELSE 4
    END, created_at, user_id
);
IF @fallback_owner_id IS NULL
    THROW 51021, 'Migration 014 requires an active member for historical ownership.', 1;

IF COL_LENGTH('app_config.background_services', 'company_id') IS NULL
    ALTER TABLE app_config.background_services ADD company_id uniqueidentifier NULL;
IF COL_LENGTH('app_config.lead_chat_resource_owners', 'company_id') IS NULL
    ALTER TABLE app_config.lead_chat_resource_owners ADD company_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.prospects', 'company_id') IS NULL
    ALTER TABLE lead_management.prospects ADD company_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.prospects', 'owner_user_id') IS NULL
    ALTER TABLE lead_management.prospects ADD owner_user_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.live_feed', 'company_id') IS NULL
    ALTER TABLE lead_management.live_feed ADD company_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.live_feed', 'owner_user_id') IS NULL
    ALTER TABLE lead_management.live_feed ADD owner_user_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.offers', 'company_id') IS NULL
    ALTER TABLE lead_management.offers ADD company_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.unsubscribe_emails', 'company_id') IS NULL
    ALTER TABLE lead_management.unsubscribe_emails ADD company_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.activity_logs', 'company_id') IS NULL
    ALTER TABLE lead_management.activity_logs ADD company_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.activity_logs', 'owner_user_id') IS NULL
    ALTER TABLE lead_management.activity_logs ADD owner_user_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.realtime_events', 'company_id') IS NULL
    ALTER TABLE lead_management.realtime_events ADD company_id uniqueidentifier NULL;
IF COL_LENGTH('lead_management.realtime_events', 'owner_user_id') IS NULL
    ALTER TABLE lead_management.realtime_events ADD owner_user_id uniqueidentifier NULL;

-- SQL Server binds column references per batch. Keep the transaction open while
-- starting a new batch so the newly added nullable columns can be backfilled.
GO

DECLARE @company_id uniqueidentifier = (
    SELECT id FROM auth.companies WHERE slug = 'energy-center-usa'
);
DECLARE @fallback_owner_id uniqueidentifier = (
    SELECT TOP (1) user_id
    FROM auth.company_memberships
    WHERE company_id = @company_id AND status = 'active'
    ORDER BY CASE role
        WHEN 'company_admin' THEN 1 WHEN 'manager' THEN 2
        WHEN 'agent' THEN 3 ELSE 4
    END, created_at, user_id
);

UPDATE app_config.background_services
SET company_id = @company_id
WHERE company_id IS NULL;

UPDATE app_config.lead_chat_resource_owners
SET company_id = @company_id
WHERE company_id IS NULL;

UPDATE prospect
SET company_id = @company_id,
    owner_user_id = COALESCE(valid_job_owner.id, @fallback_owner_id)
FROM lead_management.prospects prospect
LEFT JOIN lead_scraper.jobs job ON job.id = prospect.source_job_id
LEFT JOIN auth.users valid_job_owner ON valid_job_owner.id = job.owner_user_id
WHERE prospect.company_id IS NULL OR prospect.owner_user_id IS NULL;

UPDATE feed
SET company_id = COALESCE(prospect.company_id, @company_id),
    owner_user_id = COALESCE(prospect.owner_user_id, @fallback_owner_id)
FROM lead_management.live_feed feed
LEFT JOIN lead_management.prospects prospect ON prospect.id = feed.id
WHERE feed.company_id IS NULL OR feed.owner_user_id IS NULL;

UPDATE lead_management.offers
SET company_id = @company_id
WHERE company_id IS NULL;

UPDATE suppression
SET company_id = COALESCE(prospect.company_id, @company_id)
FROM lead_management.unsubscribe_emails suppression
LEFT JOIN lead_management.prospects prospect ON prospect.id = suppression.prospect_id
WHERE suppression.company_id IS NULL;

UPDATE activity
SET company_id = COALESCE(prospect.company_id, @company_id),
    owner_user_id = COALESCE(prospect.owner_user_id, @fallback_owner_id)
FROM lead_management.activity_logs activity
LEFT JOIN lead_management.prospects prospect ON prospect.id = activity.prospect_id
WHERE activity.company_id IS NULL OR activity.owner_user_id IS NULL;

UPDATE event
SET company_id = COALESCE(prospect.company_id, feed.company_id, @company_id),
    owner_user_id = COALESCE(prospect.owner_user_id, feed.owner_user_id, @fallback_owner_id)
FROM lead_management.realtime_events event
LEFT JOIN lead_management.prospects prospect
    ON event.event_type = 'ProspectCreated' AND prospect.id = event.record_id
LEFT JOIN lead_management.live_feed feed
    ON event.event_type <> 'ProspectCreated' AND feed.id = event.record_id
WHERE event.company_id IS NULL OR event.owner_user_id IS NULL;

IF EXISTS (
    SELECT 1
    FROM app_config.background_services WHERE company_id IS NULL
    UNION ALL SELECT 1 FROM app_config.lead_chat_resource_owners WHERE company_id IS NULL
    UNION ALL SELECT 1 FROM lead_management.prospects WHERE company_id IS NULL OR owner_user_id IS NULL
    UNION ALL SELECT 1 FROM lead_management.live_feed WHERE company_id IS NULL OR owner_user_id IS NULL
    UNION ALL SELECT 1 FROM lead_management.offers WHERE company_id IS NULL
    UNION ALL SELECT 1 FROM lead_management.unsubscribe_emails WHERE company_id IS NULL
    UNION ALL SELECT 1 FROM lead_management.activity_logs WHERE company_id IS NULL OR owner_user_id IS NULL
    UNION ALL SELECT 1 FROM lead_management.realtime_events WHERE company_id IS NULL OR owner_user_id IS NULL
)
    THROW 51022, 'Migration 014 found tenant-owned rows without a company or required owner.', 1;

IF EXISTS (
    SELECT 1
    FROM lead_management.prospects p
    LEFT JOIN auth.companies c ON c.id = p.company_id
    LEFT JOIN auth.users u ON u.id = p.owner_user_id
    WHERE c.id IS NULL OR u.id IS NULL
    UNION ALL
    SELECT 1
    FROM app_config.lead_chat_resource_owners o
    LEFT JOIN auth.companies c ON c.id = o.company_id
    LEFT JOIN auth.users u ON u.id = o.owner_user_id
    WHERE c.id IS NULL OR u.id IS NULL
)
    THROW 51023, 'Migration 014 found orphaned company or owner references.', 1;

ALTER TABLE app_config.background_services ALTER COLUMN company_id uniqueidentifier NOT NULL;
ALTER TABLE app_config.lead_chat_resource_owners ALTER COLUMN company_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.prospects ALTER COLUMN company_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.prospects ALTER COLUMN owner_user_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.live_feed ALTER COLUMN company_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.live_feed ALTER COLUMN owner_user_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.offers ALTER COLUMN company_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.unsubscribe_emails ALTER COLUMN company_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.activity_logs ALTER COLUMN company_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.activity_logs ALTER COLUMN owner_user_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.realtime_events ALTER COLUMN company_id uniqueidentifier NOT NULL;
ALTER TABLE lead_management.realtime_events ALTER COLUMN owner_user_id uniqueidentifier NOT NULL;

DECLARE @company_literal varchar(36) = CONVERT(varchar(36), @company_id);
DECLARE @owner_literal varchar(36) = CONVERT(varchar(36), @fallback_owner_id);
IF OBJECT_ID('app_config.DF_background_services_company_id', 'D') IS NULL
    EXEC('ALTER TABLE app_config.background_services ADD CONSTRAINT DF_background_services_company_id DEFAULT ''' + @company_literal + ''' FOR company_id');
IF OBJECT_ID('app_config.DF_lead_chat_resource_owners_company_id', 'D') IS NULL
    EXEC('ALTER TABLE app_config.lead_chat_resource_owners ADD CONSTRAINT DF_lead_chat_resource_owners_company_id DEFAULT ''' + @company_literal + ''' FOR company_id');
IF OBJECT_ID('lead_management.DF_prospects_company_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.prospects ADD CONSTRAINT DF_prospects_company_id DEFAULT ''' + @company_literal + ''' FOR company_id');
IF OBJECT_ID('lead_management.DF_prospects_owner_user_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.prospects ADD CONSTRAINT DF_prospects_owner_user_id DEFAULT ''' + @owner_literal + ''' FOR owner_user_id');
IF OBJECT_ID('lead_management.DF_live_feed_company_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.live_feed ADD CONSTRAINT DF_live_feed_company_id DEFAULT ''' + @company_literal + ''' FOR company_id');
IF OBJECT_ID('lead_management.DF_live_feed_owner_user_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.live_feed ADD CONSTRAINT DF_live_feed_owner_user_id DEFAULT ''' + @owner_literal + ''' FOR owner_user_id');
IF OBJECT_ID('lead_management.DF_offers_company_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.offers ADD CONSTRAINT DF_offers_company_id DEFAULT ''' + @company_literal + ''' FOR company_id');
IF OBJECT_ID('lead_management.DF_unsubscribe_emails_company_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.unsubscribe_emails ADD CONSTRAINT DF_unsubscribe_emails_company_id DEFAULT ''' + @company_literal + ''' FOR company_id');
IF OBJECT_ID('lead_management.DF_activity_logs_company_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.activity_logs ADD CONSTRAINT DF_activity_logs_company_id DEFAULT ''' + @company_literal + ''' FOR company_id');
IF OBJECT_ID('lead_management.DF_activity_logs_owner_user_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.activity_logs ADD CONSTRAINT DF_activity_logs_owner_user_id DEFAULT ''' + @owner_literal + ''' FOR owner_user_id');
IF OBJECT_ID('lead_management.DF_realtime_events_company_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.realtime_events ADD CONSTRAINT DF_realtime_events_company_id DEFAULT ''' + @company_literal + ''' FOR company_id');
IF OBJECT_ID('lead_management.DF_realtime_events_owner_user_id', 'D') IS NULL
    EXEC('ALTER TABLE lead_management.realtime_events ADD CONSTRAINT DF_realtime_events_owner_user_id DEFAULT ''' + @owner_literal + ''' FOR owner_user_id');

IF OBJECT_ID('app_config.FK_background_services_company', 'F') IS NULL
    ALTER TABLE app_config.background_services WITH CHECK ADD CONSTRAINT FK_background_services_company FOREIGN KEY(company_id) REFERENCES auth.companies(id);
IF OBJECT_ID('app_config.FK_lead_chat_resource_owners_company', 'F') IS NULL
    ALTER TABLE app_config.lead_chat_resource_owners WITH CHECK ADD CONSTRAINT FK_lead_chat_resource_owners_company FOREIGN KEY(company_id) REFERENCES auth.companies(id);
IF OBJECT_ID('lead_management.FK_prospects_company', 'F') IS NULL
    ALTER TABLE lead_management.prospects WITH CHECK ADD CONSTRAINT FK_prospects_company FOREIGN KEY(company_id) REFERENCES auth.companies(id);
IF OBJECT_ID('lead_management.FK_prospects_owner', 'F') IS NULL
    ALTER TABLE lead_management.prospects WITH CHECK ADD CONSTRAINT FK_prospects_owner FOREIGN KEY(owner_user_id) REFERENCES auth.users(id);
IF OBJECT_ID('lead_management.FK_live_feed_company', 'F') IS NULL
    ALTER TABLE lead_management.live_feed WITH CHECK ADD CONSTRAINT FK_live_feed_company FOREIGN KEY(company_id) REFERENCES auth.companies(id);
IF OBJECT_ID('lead_management.FK_live_feed_owner', 'F') IS NULL
    ALTER TABLE lead_management.live_feed WITH CHECK ADD CONSTRAINT FK_live_feed_owner FOREIGN KEY(owner_user_id) REFERENCES auth.users(id);
IF OBJECT_ID('lead_management.FK_offers_company', 'F') IS NULL
    ALTER TABLE lead_management.offers WITH CHECK ADD CONSTRAINT FK_offers_company FOREIGN KEY(company_id) REFERENCES auth.companies(id);
IF OBJECT_ID('lead_management.FK_unsubscribe_emails_company', 'F') IS NULL
    ALTER TABLE lead_management.unsubscribe_emails WITH CHECK ADD CONSTRAINT FK_unsubscribe_emails_company FOREIGN KEY(company_id) REFERENCES auth.companies(id);
IF OBJECT_ID('lead_management.FK_activity_logs_company', 'F') IS NULL
    ALTER TABLE lead_management.activity_logs WITH CHECK ADD CONSTRAINT FK_activity_logs_company FOREIGN KEY(company_id) REFERENCES auth.companies(id);
IF OBJECT_ID('lead_management.FK_activity_logs_owner', 'F') IS NULL
    ALTER TABLE lead_management.activity_logs WITH CHECK ADD CONSTRAINT FK_activity_logs_owner FOREIGN KEY(owner_user_id) REFERENCES auth.users(id);
IF OBJECT_ID('lead_management.FK_realtime_events_company', 'F') IS NULL
    ALTER TABLE lead_management.realtime_events WITH CHECK ADD CONSTRAINT FK_realtime_events_company FOREIGN KEY(company_id) REFERENCES auth.companies(id);
IF OBJECT_ID('lead_management.FK_realtime_events_owner', 'F') IS NULL
    ALTER TABLE lead_management.realtime_events WITH CHECK ADD CONSTRAINT FK_realtime_events_owner FOREIGN KEY(owner_user_id) REFERENCES auth.users(id);

DECLARE @pk_name sysname;
DECLARE @ddl nvarchar(max);
IF NOT EXISTS (
    SELECT 1 FROM sys.key_constraints kc
    JOIN sys.index_columns ic ON ic.object_id=kc.parent_object_id AND ic.index_id=kc.unique_index_id
    JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
    WHERE kc.parent_object_id=OBJECT_ID('app_config.background_services')
      AND kc.type='PK' AND c.name='company_id'
)
BEGIN
    SELECT @pk_name = name FROM sys.key_constraints
    WHERE parent_object_id=OBJECT_ID('app_config.background_services') AND type='PK';
    IF @pk_name IS NOT NULL
    BEGIN
        SET @ddl = N'ALTER TABLE app_config.background_services DROP CONSTRAINT ' + QUOTENAME(@pk_name);
        EXEC sys.sp_executesql @ddl;
    END;
    ALTER TABLE app_config.background_services ADD CONSTRAINT PK_background_services PRIMARY KEY(company_id, code);
END;

SET @pk_name = NULL;
IF NOT EXISTS (
    SELECT 1 FROM sys.key_constraints kc
    JOIN sys.index_columns ic ON ic.object_id=kc.parent_object_id AND ic.index_id=kc.unique_index_id
    JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
    WHERE kc.parent_object_id=OBJECT_ID('app_config.lead_chat_resource_owners')
      AND kc.type='PK' AND c.name='company_id'
)
BEGIN
    SELECT @pk_name = name FROM sys.key_constraints
    WHERE parent_object_id=OBJECT_ID('app_config.lead_chat_resource_owners') AND type='PK';
    IF @pk_name IS NOT NULL
    BEGIN
        SET @ddl = N'ALTER TABLE app_config.lead_chat_resource_owners DROP CONSTRAINT ' + QUOTENAME(@pk_name);
        EXEC sys.sp_executesql @ddl;
    END;
    ALTER TABLE app_config.lead_chat_resource_owners ADD CONSTRAINT PK_lead_chat_resource_owners PRIMARY KEY(company_id, resource_type, resource_id);
END;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.prospects') AND name='UX_prospects_idempotency_key')
    DROP INDEX UX_prospects_idempotency_key ON lead_management.prospects;
CREATE UNIQUE INDEX UX_prospects_idempotency_key ON lead_management.prospects(company_id, idempotency_key) WHERE idempotency_key IS NOT NULL;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.prospects') AND name='UX_prospects_normalized_email')
    DROP INDEX UX_prospects_normalized_email ON lead_management.prospects;
CREATE UNIQUE INDEX UX_prospects_normalized_email ON lead_management.prospects(company_id, normalized_email) WHERE normalized_email IS NOT NULL;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.unsubscribe_emails') AND name='UX_unsubscribe_active_email')
    DROP INDEX UX_unsubscribe_active_email ON lead_management.unsubscribe_emails;
CREATE UNIQUE INDEX UX_unsubscribe_active_email ON lead_management.unsubscribe_emails(company_id, email) WHERE resubscribed_at IS NULL;

IF EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.activity_logs') AND name='UX_activity_dedupe')
    DROP INDEX UX_activity_dedupe ON lead_management.activity_logs;
CREATE UNIQUE INDEX UX_activity_dedupe ON lead_management.activity_logs(company_id, dedupe_key) WHERE dedupe_key IS NOT NULL;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.prospects') AND name='IX_prospects_company_owner_created')
    CREATE INDEX IX_prospects_company_owner_created ON lead_management.prospects(company_id, owner_user_id, created_at DESC, id DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.live_feed') AND name='IX_live_feed_company_owner_created')
    CREATE INDEX IX_live_feed_company_owner_created ON lead_management.live_feed(company_id, owner_user_id, created_at DESC, id DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.offers') AND name='IX_offers_company_created')
    CREATE INDEX IX_offers_company_created ON lead_management.offers(company_id, created_at DESC, id DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.activity_logs') AND name='IX_activity_company_owner_created')
    CREATE INDEX IX_activity_company_owner_created ON lead_management.activity_logs(company_id, owner_user_id, created_at DESC, id DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.realtime_events') AND name='IX_realtime_company_pending')
    CREATE INDEX IX_realtime_company_pending ON lead_management.realtime_events(company_id, processed_at, id) INCLUDE(event_type, record_id, owner_user_id);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('app_config.lead_chat_resource_owners') AND name='IX_lead_chat_resource_owners_company_user')
    CREATE INDEX IX_lead_chat_resource_owners_company_user ON app_config.lead_chat_resource_owners(company_id, owner_user_id, resource_type, created_at DESC);

EXEC(N'
CREATE OR ALTER TRIGGER lead_management.trg_prospects_changes ON lead_management.prospects AFTER INSERT,UPDATE AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @actor nvarchar(200)=COALESCE(CONVERT(nvarchar(200),SESSION_CONTEXT(N''app.actor'')),''Scraper / Database'');
    INSERT lead_management.activity_logs(company_id,owner_user_id,event_type,source,prospect_id,prospect_display_id,prospect_name,old_status,new_status,message,actor,metadata)
    SELECT i.company_id,i.owner_user_id,CASE WHEN d.id IS NULL THEN ''prospect_created'' ELSE ''prospect_status_changed'' END,''Prospects'',i.id,i.display_id,i.name,d.status,i.status,i.display_id+'' (''+i.name+'') ''+CASE WHEN d.id IS NULL THEN ''was added to Prospects with status ''+i.status+''.'' ELSE ''changed status from ''+d.status+'' to ''+i.status+''.'' END,@actor,(SELECT CASE WHEN d.id IS NULL THEN ''INSERT'' ELSE ''UPDATE'' END operation,i.type,i.zipcode FOR JSON PATH,WITHOUT_ARRAY_WRAPPER)
    FROM inserted i LEFT JOIN deleted d ON d.id=i.id WHERE d.id IS NULL OR ISNULL(d.status,'''')<>ISNULL(i.status,'''');
    INSERT lead_management.realtime_events(company_id,owner_user_id,event_type,record_id)
    SELECT i.company_id,i.owner_user_id,''ProspectCreated'',i.id FROM inserted i LEFT JOIN deleted d ON d.id=i.id WHERE d.id IS NULL;
END;');

EXEC(N'
CREATE OR ALTER TRIGGER lead_management.trg_live_feed_changes ON lead_management.live_feed AFTER INSERT,UPDATE AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @actor nvarchar(200)=COALESCE(CONVERT(nvarchar(200),SESSION_CONTEXT(N''app.actor'')),''Live Feed process'');
    INSERT lead_management.activity_logs(company_id,owner_user_id,event_type,source,prospect_id,prospect_display_id,prospect_name,old_status,new_status,message,actor,metadata)
    SELECT i.company_id,i.owner_user_id,CASE WHEN d.id IS NULL THEN ''live_feed_created'' ELSE ''live_feed_updated'' END,''Live Feed'',i.id,i.display_id,i.name,d.status,i.status,i.display_id+'' (''+i.name+'') ''+CASE WHEN d.id IS NULL THEN ''entered Live Feed with status ''+i.status+''.'' ELSE ''was updated in Live Feed with status ''+i.status+''.'' END,@actor,(SELECT CASE WHEN d.id IS NULL THEN ''INSERT'' ELSE ''UPDATE'' END operation,i.opened_at openedAt FOR JSON PATH,WITHOUT_ARRAY_WRAPPER)
    FROM inserted i LEFT JOIN deleted d ON d.id=i.id WHERE d.id IS NULL OR ISNULL(d.status,'''')<>ISNULL(i.status,'''') OR ISNULL(d.opened_at,''1900-01-01'')<>ISNULL(i.opened_at,''1900-01-01'');
    INSERT lead_management.realtime_events(company_id,owner_user_id,event_type,record_id)
    SELECT i.company_id,i.owner_user_id,CASE WHEN d.id IS NULL THEN ''LiveFeedRecordCreated'' ELSE ''LiveFeedRecordUpdated'' END,i.id FROM inserted i LEFT JOIN deleted d ON d.id=i.id;
END;');

COMMIT;
