SET NOCOUNT ON;

IF COL_LENGTH('lead_management.prospects', 'custom_fields') IS NULL
    ALTER TABLE lead_management.prospects
        ADD custom_fields nvarchar(max) NULL;

IF NOT EXISTS (
    SELECT 1 FROM sys.check_constraints
    WHERE name = 'CK_prospects_custom_fields_json'
      AND parent_object_id = OBJECT_ID('lead_management.prospects'))
    EXEC(N'ALTER TABLE lead_management.prospects WITH CHECK
        ADD CONSTRAINT CK_prospects_custom_fields_json
        CHECK(custom_fields IS NULL OR ISJSON(custom_fields)=1);');
