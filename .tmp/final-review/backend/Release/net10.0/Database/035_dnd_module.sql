SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRANSACTION;

IF NOT EXISTS (SELECT 1 FROM auth.modules WHERE code = 'dnd')
    INSERT INTO auth.modules(code, name, sort_order)
    VALUES('dnd', 'DND', 3);
ELSE
    UPDATE auth.modules SET name = 'DND' WHERE code = 'dnd';

-- DND was previously bundled with Prospects. Preserve every existing user's
-- access while allowing administrators to manage it independently afterward.
INSERT INTO auth.user_modules(user_id, module_code, assigned_by)
SELECT prospects.user_id, 'dnd', prospects.assigned_by
FROM auth.user_modules prospects
WHERE prospects.module_code = 'prospects'
  AND NOT EXISTS
  (
      SELECT 1
      FROM auth.user_modules existing
      WHERE existing.user_id = prospects.user_id
        AND existing.module_code = 'dnd'
  );

COMMIT TRANSACTION;
