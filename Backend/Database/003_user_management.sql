BEGIN;

CREATE TABLE IF NOT EXISTS auth.modules (
    code varchar(50) PRIMARY KEY,
    name varchar(100) NOT NULL UNIQUE,
    sort_order smallint NOT NULL,
    CONSTRAINT modules_code_format_check CHECK (code ~ '^[a-z][a-z0-9_]*$')
);

CREATE TABLE IF NOT EXISTS auth.user_modules (
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    module_code varchar(50) NOT NULL REFERENCES auth.modules(code) ON DELETE RESTRICT,
    assigned_by uuid REFERENCES auth.users(id) ON DELETE SET NULL,
    assigned_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, module_code)
);

CREATE INDEX IF NOT EXISTS user_modules_module_code_idx
    ON auth.user_modules (module_code);

CREATE UNIQUE INDEX IF NOT EXISTS users_username_lower_unique
    ON auth.users (lower(username));

INSERT INTO auth.modules (code, name, sort_order) VALUES
    ('live_feed', 'Live Feed', 1),
    ('prospects', 'Prospects', 2),
    ('scraper', 'Scraper', 3),
    ('activity_logs', 'Activity Logs', 4),
    ('settings', 'Settings', 5)
ON CONFLICT (code) DO UPDATE
SET name = EXCLUDED.name,
    sort_order = EXCLUDED.sort_order;

INSERT INTO auth.user_modules (user_id, module_code)
SELECT DISTINCT ur.user_id, m.code
FROM auth.user_roles AS ur
JOIN auth.roles AS r ON r.id = ur.role_id
JOIN auth.modules AS m ON
       r.code IN ('super_admin', 'admin')
    OR (r.code = 'manager' AND m.code <> 'settings')
    OR (r.code IN ('agent', 'viewer') AND m.code IN ('live_feed', 'prospects'))
ON CONFLICT (user_id, module_code) DO NOTHING;

COMMIT;
