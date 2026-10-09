SET XACT_ABORT ON;
BEGIN TRANSACTION;

-- Tenant API authorization is derived from auth.role_permissions. Databases
-- restored from an older schema can contain users, memberships, and modules
-- without the corresponding role-permission rows, causing every protected
-- company API to return 403. Keep this repair idempotent so startup can safely
-- apply it to existing and newly provisioned environments.
DECLARE @role_permissions TABLE
(
    role varchar(32) NOT NULL,
    permission_code varchar(100) NOT NULL,
    PRIMARY KEY (role, permission_code)
);

INSERT INTO @role_permissions(role, permission_code)
VALUES
    ('viewer', 'prospects.read'),
    ('viewer', 'live_feed.read'),
    ('viewer', 'offers.read'),
    ('viewer', 'activity_logs.read'),
    ('viewer', 'lead_search.conversations.read'),
    ('viewer', 'lead_search.jobs.read'),
    ('viewer', 'lead_search.schedules.read');

INSERT INTO @role_permissions(role, permission_code)
SELECT 'agent', permission_code
FROM @role_permissions
WHERE role = 'viewer';

INSERT INTO @role_permissions(role, permission_code)
VALUES
    ('agent', 'prospects.create'),
    ('agent', 'prospects.update'),
    ('agent', 'prospects.export'),
    ('agent', 'live_feed.update'),
    ('agent', 'live_feed.export'),
    ('agent', 'offers.create'),
    ('agent', 'offers.update'),
    ('agent', 'activity_logs.export'),
    ('agent', 'lead_search.jobs.create'),
    ('agent', 'lead_search.jobs.cancel'),
    ('agent', 'lead_search.schedules.create'),
    ('agent', 'lead_search.schedules.update'),
    ('agent', 'lead_search.schedules.run'),
    ('agent', 'integrations.dispatch');

INSERT INTO @role_permissions(role, permission_code)
SELECT 'manager', permission_code
FROM @role_permissions
WHERE role = 'agent';

INSERT INTO @role_permissions(role, permission_code)
VALUES
    ('manager', 'company.settings.read'),
    ('manager', 'members.read'),
    ('manager', 'prospects.delete'),
    ('manager', 'suppression.read'),
    ('manager', 'suppression.manage'),
    ('manager', 'offers.delete'),
    ('manager', 'offers.activate'),
    ('manager', 'offers.approve'),
    ('manager', 'lead_search.conversations.manage'),
    ('manager', 'integrations.read');

INSERT INTO @role_permissions(role, permission_code)
SELECT 'company_admin', code
FROM auth.permissions;

INSERT INTO auth.role_permissions(role, permission_code)
SELECT source.role, source.permission_code
FROM @role_permissions source
INNER JOIN auth.permissions permission
    ON permission.code = source.permission_code
WHERE NOT EXISTS
(
    SELECT 1
    FROM auth.role_permissions target
    WHERE target.role = source.role
      AND target.permission_code = source.permission_code
);

COMMIT TRANSACTION;
