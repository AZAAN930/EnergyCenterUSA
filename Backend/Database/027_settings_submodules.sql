SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRANSACTION;

DECLARE @settings_modules TABLE
(
    code varchar(50) NOT NULL PRIMARY KEY,
    name varchar(100) NOT NULL,
    sort_order smallint NOT NULL
);

INSERT INTO @settings_modules(code, name, sort_order)
VALUES
    ('settings_account', 'Settings - Account', 81),
    ('settings_users', 'Settings - User Management', 82),
    ('settings_mailboxes', 'Settings - Connected Mailboxes', 83),
    ('settings_background_services', 'Settings - Background Services', 84);

INSERT INTO auth.modules(code, name, sort_order)
SELECT source.code, source.name, source.sort_order
FROM @settings_modules source
WHERE NOT EXISTS (SELECT 1 FROM auth.modules target WHERE target.code = source.code);

-- Preserve existing access: anyone who already has Settings receives every configurable submodule.
INSERT INTO auth.user_modules(user_id, module_code, assigned_by)
SELECT parent.user_id, child.code, parent.assigned_by
FROM auth.user_modules parent
CROSS JOIN @settings_modules child
WHERE parent.module_code = 'settings'
  AND NOT EXISTS
  (
      SELECT 1
      FROM auth.user_modules existing
      WHERE existing.user_id = parent.user_id
        AND existing.module_code = child.code
  );

COMMIT TRANSACTION;
