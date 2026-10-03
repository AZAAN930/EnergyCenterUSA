SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID('auth.companies', 'U') IS NULL
BEGIN
    CREATE TABLE auth.companies
    (
        id uniqueidentifier NOT NULL
            CONSTRAINT DF_companies_id DEFAULT NEWSEQUENTIALID(),
        name nvarchar(200) NOT NULL,
        slug varchar(100) NOT NULL,
        status varchar(20) NOT NULL
            CONSTRAINT DF_companies_status DEFAULT 'active',
        created_by uniqueidentifier NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_companies_created_at DEFAULT SYSUTCDATETIME(),
        updated_at datetimeoffset NOT NULL
            CONSTRAINT DF_companies_updated_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_companies PRIMARY KEY (id),
        CONSTRAINT UQ_companies_slug UNIQUE (slug),
        CONSTRAINT CK_companies_name CHECK (LEN(LTRIM(RTRIM(name))) BETWEEN 1 AND 200),
        CONSTRAINT CK_companies_slug CHECK (
            LEN(slug) BETWEEN 1 AND 100
            AND slug = LOWER(LTRIM(RTRIM(slug)))
            AND slug NOT LIKE '% %'
        ),
        CONSTRAINT CK_companies_status CHECK (status IN ('active', 'suspended', 'deactivated')),
        CONSTRAINT FK_companies_created_by FOREIGN KEY (created_by) REFERENCES auth.users(id)
    );
END;

IF OBJECT_ID('auth.permissions', 'U') IS NULL
BEGIN
    CREATE TABLE auth.permissions
    (
        code varchar(100) NOT NULL,
        name nvarchar(150) NOT NULL,
        description nvarchar(500) NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_permissions_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_permissions PRIMARY KEY (code),
        CONSTRAINT UQ_permissions_name UNIQUE (name),
        CONSTRAINT CK_permissions_code CHECK (
            LEN(code) BETWEEN 3 AND 100
            AND code = LOWER(LTRIM(RTRIM(code)))
            AND code NOT LIKE '% %'
        )
    );
END;

IF OBJECT_ID('auth.company_memberships', 'U') IS NULL
BEGIN
    CREATE TABLE auth.company_memberships
    (
        company_id uniqueidentifier NOT NULL,
        user_id uniqueidentifier NOT NULL,
        role varchar(32) NOT NULL,
        status varchar(20) NOT NULL
            CONSTRAINT DF_company_memberships_status DEFAULT 'active',
        created_by uniqueidentifier NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_company_memberships_created_at DEFAULT SYSUTCDATETIME(),
        updated_at datetimeoffset NOT NULL
            CONSTRAINT DF_company_memberships_updated_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_company_memberships PRIMARY KEY (company_id, user_id),
        CONSTRAINT FK_company_memberships_company FOREIGN KEY (company_id)
            REFERENCES auth.companies(id),
        CONSTRAINT FK_company_memberships_user FOREIGN KEY (user_id)
            REFERENCES auth.users(id),
        CONSTRAINT FK_company_memberships_created_by FOREIGN KEY (created_by)
            REFERENCES auth.users(id),
        CONSTRAINT CK_company_memberships_role CHECK (
            role IN ('company_admin', 'manager', 'agent', 'viewer')
        ),
        CONSTRAINT CK_company_memberships_status CHECK (
            status IN ('invited', 'active', 'suspended')
        )
    );

    CREATE INDEX IX_company_memberships_user
        ON auth.company_memberships(user_id, status)
        INCLUDE(company_id, role);
    CREATE INDEX IX_company_memberships_company_role
        ON auth.company_memberships(company_id, role, status)
        INCLUDE(user_id);
END;

IF OBJECT_ID('auth.role_permissions', 'U') IS NULL
BEGIN
    CREATE TABLE auth.role_permissions
    (
        role varchar(32) NOT NULL,
        permission_code varchar(100) NOT NULL,
        created_at datetimeoffset NOT NULL
            CONSTRAINT DF_role_permissions_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT PK_role_permissions PRIMARY KEY (role, permission_code),
        CONSTRAINT FK_role_permissions_permission FOREIGN KEY (permission_code)
            REFERENCES auth.permissions(code) ON DELETE CASCADE,
        CONSTRAINT CK_role_permissions_role CHECK (
            role IN ('company_admin', 'manager', 'agent', 'viewer')
        )
    );

    CREATE INDEX IX_role_permissions_permission
        ON auth.role_permissions(permission_code, role);
END;

DECLARE @permissions TABLE
(
    code varchar(100) NOT NULL PRIMARY KEY,
    name nvarchar(150) NOT NULL,
    description nvarchar(500) NULL
);

INSERT INTO @permissions(code, name, description)
VALUES
    ('company.settings.read', 'View company settings', 'View non-secret settings for the active company.'),
    ('company.settings.update', 'Update company settings', 'Update settings for the active company.'),
    ('members.read', 'View company members', 'View memberships in the active company.'),
    ('members.manage', 'Manage company members', 'Invite, update, suspend, and reset eligible company members.'),
    ('prospects.read', 'View prospects', 'View authorized prospects in the active company.'),
    ('prospects.create', 'Create prospects', 'Create prospects in the active company.'),
    ('prospects.update', 'Update prospects', 'Update authorized prospects in the active company.'),
    ('prospects.delete', 'Delete prospects', 'Delete authorized prospects in the active company.'),
    ('prospects.export', 'Export prospects', 'Export authorized prospects from the active company.'),
    ('suppression.read', 'View suppression list', 'View the active company email suppression list.'),
    ('suppression.manage', 'Manage suppression list', 'Manage suppression records in the active company.'),
    ('live_feed.read', 'View live feed', 'View authorized live-feed records in the active company.'),
    ('live_feed.update', 'Update live feed', 'Update authorized live-feed records in the active company.'),
    ('live_feed.export', 'Export live feed', 'Export authorized live-feed records from the active company.'),
    ('offers.read', 'View offers', 'View offers in the active company.'),
    ('offers.create', 'Create offers', 'Create offers in the active company.'),
    ('offers.update', 'Update offers', 'Update offers in the active company.'),
    ('offers.delete', 'Delete offers', 'Delete offers in the active company.'),
    ('offers.activate', 'Activate offers', 'Activate approved offers in the active company.'),
    ('offers.approve', 'Approve offers', 'Approve or reject offers in the active company.'),
    ('activity_logs.read', 'View activity logs', 'View authorized activity in the active company.'),
    ('activity_logs.export', 'Export activity logs', 'Export authorized activity from the active company.'),
    ('lead_search.conversations.read', 'View lead-search conversations', 'View authorized lead-search conversations.'),
    ('lead_search.conversations.manage', 'Manage lead-search conversations', 'View company users'' lead-search conversations.'),
    ('lead_search.jobs.read', 'View lead-search jobs', 'View authorized lead-search jobs.'),
    ('lead_search.jobs.create', 'Create lead-search jobs', 'Create lead-search jobs in the active company.'),
    ('lead_search.jobs.cancel', 'Cancel lead-search jobs', 'Cancel authorized lead-search jobs.'),
    ('lead_search.schedules.read', 'View lead-search schedules', 'View authorized lead-search schedules.'),
    ('lead_search.schedules.create', 'Create lead-search schedules', 'Create lead-search schedules in the active company.'),
    ('lead_search.schedules.update', 'Update lead-search schedules', 'Update authorized lead-search schedules.'),
    ('lead_search.schedules.run', 'Run lead-search schedules', 'Run authorized lead-search schedules immediately.'),
    ('integrations.read', 'View integrations', 'View masked integration configuration for the active company.'),
    ('integrations.manage', 'Manage integrations', 'Manage integration configuration for the active company.'),
    ('integrations.dispatch', 'Dispatch integrations', 'Dispatch configured integrations for authorized resources.');

INSERT INTO auth.permissions(code, name, description)
SELECT source.code, source.name, source.description
FROM @permissions source
WHERE NOT EXISTS (
    SELECT 1 FROM auth.permissions target WHERE target.code = source.code
);

DECLARE @role_permissions TABLE
(
    role varchar(32) NOT NULL,
    permission_code varchar(100) NOT NULL,
    PRIMARY KEY (role, permission_code)
);

-- Viewer: read-only access to ordinary company resources.
INSERT INTO @role_permissions(role, permission_code)
VALUES
    ('viewer', 'prospects.read'),
    ('viewer', 'live_feed.read'),
    ('viewer', 'offers.read'),
    ('viewer', 'activity_logs.read'),
    ('viewer', 'lead_search.conversations.read'),
    ('viewer', 'lead_search.jobs.read'),
    ('viewer', 'lead_search.schedules.read');

-- Agent: viewer permissions plus day-to-day prospecting work.
INSERT INTO @role_permissions(role, permission_code)
SELECT 'agent', permission_code FROM @role_permissions WHERE role = 'viewer';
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

-- Manager: agent permissions plus company-wide operational control.
INSERT INTO @role_permissions(role, permission_code)
SELECT 'manager', permission_code FROM @role_permissions WHERE role = 'agent';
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

-- Company Admin: every company-scoped permission. Super Admin remains a platform role.
INSERT INTO @role_permissions(role, permission_code)
SELECT 'company_admin', code FROM @permissions;

INSERT INTO auth.role_permissions(role, permission_code)
SELECT source.role, source.permission_code
FROM @role_permissions source
WHERE NOT EXISTS (
    SELECT 1
    FROM auth.role_permissions target
    WHERE target.role = source.role
      AND target.permission_code = source.permission_code
);

DECLARE @bootstrap_user_id uniqueidentifier = (
    SELECT TOP (1) ur.user_id
    FROM auth.user_roles ur
    INNER JOIN auth.roles r ON r.id = ur.role_id
    WHERE r.code = 'super_admin'
    ORDER BY ur.assigned_at, ur.user_id
);
DECLARE @default_company_id uniqueidentifier = (
    SELECT id FROM auth.companies WHERE slug = 'energy-center-usa'
);

IF @default_company_id IS NULL
BEGIN
    SET @default_company_id = NEWID();
    INSERT INTO auth.companies(id, name, slug, status, created_by)
    VALUES(@default_company_id, N'Energy Center USA', 'energy-center-usa', 'active', @bootstrap_user_id);
END;

;WITH ranked_company_roles AS
(
    SELECT
        ur.user_id,
        MAX(CASE r.code
            WHEN 'admin' THEN 4
            WHEN 'manager' THEN 3
            WHEN 'agent' THEN 2
            WHEN 'viewer' THEN 1
            ELSE 0
        END) AS role_rank
    FROM auth.user_roles ur
    INNER JOIN auth.roles r ON r.id = ur.role_id
    WHERE r.code IN ('admin', 'manager', 'agent', 'viewer')
    GROUP BY ur.user_id
)
INSERT INTO auth.company_memberships(company_id, user_id, role, status, created_by)
SELECT
    @default_company_id,
    users.id,
    CASE ranked.role_rank
        WHEN 4 THEN 'company_admin'
        WHEN 3 THEN 'manager'
        WHEN 2 THEN 'agent'
        ELSE 'viewer'
    END,
    CASE WHEN users.is_active = 1 THEN 'active' ELSE 'suspended' END,
    @bootstrap_user_id
FROM ranked_company_roles ranked
INNER JOIN auth.users users ON users.id = ranked.user_id
WHERE NOT EXISTS (
    SELECT 1
    FROM auth.company_memberships membership
    WHERE membership.company_id = @default_company_id
      AND membership.user_id = users.id
);

COMMIT;

