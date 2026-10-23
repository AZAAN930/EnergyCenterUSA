SET NOCOUNT ON;
SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF NOT EXISTS (SELECT 1 FROM auth.modules WHERE code='overview')
    INSERT auth.modules(code,name,sort_order) VALUES('overview','Overview',1);
IF NOT EXISTS (SELECT 1 FROM auth.modules WHERE code='inbox')
    INSERT auth.modules(code,name,sort_order) VALUES('inbox','Inbox',6);

INSERT auth.user_modules(user_id,module_code,assigned_by)
SELECT existing.user_id,'overview',existing.assigned_by
FROM auth.user_modules existing
WHERE existing.module_code='prospects'
  AND NOT EXISTS (SELECT 1 FROM auth.user_modules target WHERE target.user_id=existing.user_id AND target.module_code='overview');

INSERT auth.user_modules(user_id,module_code,assigned_by)
SELECT existing.user_id,'inbox',existing.assigned_by
FROM auth.user_modules existing
WHERE existing.module_code='scraper'
  AND NOT EXISTS (SELECT 1 FROM auth.user_modules target WHERE target.user_id=existing.user_id AND target.module_code='inbox');

COMMIT TRANSACTION;