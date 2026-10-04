SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('lead_management.prospects', 'email_tracking_token') IS NULL
    ALTER TABLE lead_management.prospects ADD email_tracking_token uniqueidentifier NULL;
IF COL_LENGTH('lead_management.prospects', 'opened_at') IS NULL
    ALTER TABLE lead_management.prospects ADD opened_at datetimeoffset NULL;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('lead_management.prospects') AND name='UX_prospects_email_tracking_token')
    EXEC(N'CREATE UNIQUE INDEX UX_prospects_email_tracking_token ON lead_management.prospects(email_tracking_token) WHERE email_tracking_token IS NOT NULL;');

EXEC(N'
CREATE OR ALTER TRIGGER lead_management.trg_prospects_changes ON lead_management.prospects AFTER INSERT,UPDATE AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @actor nvarchar(200)=COALESCE(CONVERT(nvarchar(200),SESSION_CONTEXT(N''app.actor'')),''Scraper / Database'');
    INSERT lead_management.activity_logs(company_id,owner_user_id,event_type,source,prospect_id,prospect_display_id,prospect_name,old_status,new_status,message,actor,metadata)
    SELECT i.company_id,i.owner_user_id,CASE WHEN d.id IS NULL THEN ''prospect_created'' ELSE ''prospect_status_changed'' END,''Prospects'',i.id,i.display_id,i.name,d.status,i.status,i.display_id+'' (''+i.name+'') ''+CASE WHEN d.id IS NULL THEN ''was added to Prospects with status ''+i.status+''.'' ELSE ''changed status from ''+d.status+'' to ''+i.status+''.'' END,@actor,(SELECT CASE WHEN d.id IS NULL THEN ''INSERT'' ELSE ''UPDATE'' END operation,i.type,i.zipcode FOR JSON PATH,WITHOUT_ARRAY_WRAPPER)
    FROM inserted i LEFT JOIN deleted d ON d.id=i.id WHERE d.id IS NULL OR ISNULL(d.status,'''')<>ISNULL(i.status,'''');
    INSERT lead_management.realtime_events(company_id,owner_user_id,event_type,record_id)
    SELECT i.company_id,i.owner_user_id,CASE WHEN d.id IS NULL THEN ''ProspectCreated'' ELSE ''ProspectUpdated'' END,i.id
    FROM inserted i LEFT JOIN deleted d ON d.id=i.id
    WHERE d.id IS NULL OR ISNULL(d.status,'''')<>ISNULL(i.status,'''');
END;');

COMMIT TRANSACTION;
