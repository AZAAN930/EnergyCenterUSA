SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRANSACTION;

IF NOT EXISTS (SELECT 1 FROM auth.modules WHERE code = 'campaigns')
    INSERT INTO auth.modules(code, name, sort_order)
    VALUES('campaigns', 'Campaigns', 3);
ELSE
    UPDATE auth.modules SET name = 'Campaigns' WHERE code = 'campaigns';

COMMIT TRANSACTION;
