BEGIN;

CREATE TABLE IF NOT EXISTS lead_management.activity_logs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_type varchar(64) NOT NULL,
    source varchar(32) NOT NULL,
    prospect_id bigint,
    prospect_display_id varchar(64),
    prospect_name varchar(200),
    old_status varchar(100),
    new_status varchar(100),
    message text NOT NULL,
    actor varchar(200) NOT NULL DEFAULT 'System',
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    dedupe_key text UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_activity_logs_created_at
    ON lead_management.activity_logs (created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS ix_activity_logs_source_created_at
    ON lead_management.activity_logs (source, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_activity_logs_event_type_created_at
    ON lead_management.activity_logs (event_type, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_activity_logs_prospect_id
    ON lead_management.activity_logs (prospect_id, created_at DESC)
    WHERE prospect_id IS NOT NULL;

CREATE OR REPLACE FUNCTION lead_management.capture_activity_log()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, lead_management
AS $function$
DECLARE
    configured_actor text := NULLIF(current_setting('app.actor', true), '');
    lead_label text;
BEGIN
    lead_label := COALESCE(NEW.display_id, 'Prospect #' || NEW.id::text);

    IF TG_TABLE_NAME = 'prospects' THEN
        IF TG_OP = 'INSERT' THEN
            INSERT INTO lead_management.activity_logs (
                event_type, source, prospect_id, prospect_display_id, prospect_name,
                new_status, message, actor, metadata
            ) VALUES (
                'prospect_created',
                'Prospects',
                NEW.id,
                NEW.display_id,
                NEW.name,
                NEW.status,
                lead_label || ' (' || NEW.name || ') was added to Prospects with status ' || NEW.status || '.',
                COALESCE(configured_actor, 'Scraper / Database'),
                jsonb_build_object('operation', TG_OP, 'type', NEW.type, 'zipcode', NEW.zipcode)
            );
        ELSIF TG_OP = 'UPDATE' AND OLD.status IS DISTINCT FROM NEW.status THEN
            INSERT INTO lead_management.activity_logs (
                event_type, source, prospect_id, prospect_display_id, prospect_name,
                old_status, new_status, message, actor, metadata
            ) VALUES (
                'prospect_status_changed',
                'Prospects',
                NEW.id,
                NEW.display_id,
                NEW.name,
                OLD.status,
                NEW.status,
                lead_label || ' (' || NEW.name || ') changed status from ' || OLD.status || ' to ' || NEW.status || '.',
                COALESCE(configured_actor, 'Database process'),
                jsonb_build_object('operation', TG_OP, 'type', NEW.type, 'zipcode', NEW.zipcode)
            );
        END IF;
    ELSIF TG_TABLE_NAME = 'live_feed' THEN
        IF TG_OP = 'INSERT' THEN
            INSERT INTO lead_management.activity_logs (
                event_type, source, prospect_id, prospect_display_id, prospect_name,
                new_status, message, actor, metadata
            ) VALUES (
                'live_feed_created',
                'Live Feed',
                NEW.id,
                NEW.display_id,
                NEW.name,
                NEW.status,
                lead_label || ' (' || NEW.name || ') entered Live Feed with status ' || NEW.status || '.',
                COALESCE(configured_actor, 'Live Feed process'),
                jsonb_build_object('operation', TG_OP, 'openedAt', NEW.opened_at)
            );
        ELSIF TG_OP = 'UPDATE'
              AND (OLD.status IS DISTINCT FROM NEW.status OR OLD.opened_at IS DISTINCT FROM NEW.opened_at) THEN
            INSERT INTO lead_management.activity_logs (
                event_type, source, prospect_id, prospect_display_id, prospect_name,
                old_status, new_status, message, actor, metadata
            ) VALUES (
                'live_feed_updated',
                'Live Feed',
                NEW.id,
                NEW.display_id,
                NEW.name,
                OLD.status,
                NEW.status,
                lead_label || ' (' || NEW.name || ') was updated in Live Feed with status ' || NEW.status || '.',
                COALESCE(configured_actor, 'Live Feed process'),
                jsonb_build_object('operation', TG_OP, 'openedAt', NEW.opened_at)
            );
        END IF;
    END IF;

    RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS trg_prospects_activity_log ON lead_management.prospects;
CREATE TRIGGER trg_prospects_activity_log
AFTER INSERT OR UPDATE OF status ON lead_management.prospects
FOR EACH ROW EXECUTE FUNCTION lead_management.capture_activity_log();

DROP TRIGGER IF EXISTS trg_live_feed_activity_log ON lead_management.live_feed;
CREATE TRIGGER trg_live_feed_activity_log
AFTER INSERT OR UPDATE OF status, opened_at ON lead_management.live_feed
FOR EACH ROW EXECUTE FUNCTION lead_management.capture_activity_log();

INSERT INTO lead_management.activity_logs (
    event_type, source, prospect_id, prospect_display_id, prospect_name,
    new_status, message, actor, metadata, dedupe_key, created_at
)
SELECT
    'prospect_created',
    'Prospects',
    p.id,
    p.display_id,
    p.name,
    p.status,
    COALESCE(p.display_id, 'Prospect #' || p.id::text) || ' (' || p.name ||
        ') was added to Prospects with status ' || p.status || '.',
    'Historical backfill',
    jsonb_build_object('operation', 'BACKFILL', 'type', p.type, 'zipcode', p.zipcode),
    'prospect-created:' || p.id::text,
    p.created_at
FROM lead_management.prospects AS p
ON CONFLICT (dedupe_key) DO NOTHING;

INSERT INTO lead_management.activity_logs (
    event_type, source, prospect_id, prospect_display_id, prospect_name,
    new_status, message, actor, metadata, dedupe_key, created_at
)
SELECT
    'live_feed_created',
    'Live Feed',
    lf.id,
    lf.display_id,
    lf.name,
    lf.status,
    COALESCE(lf.display_id, 'Prospect #' || lf.id::text) || ' (' || lf.name ||
        ') entered Live Feed with status ' || lf.status || '.',
    'Historical backfill',
    jsonb_build_object('operation', 'BACKFILL', 'openedAt', lf.opened_at),
    'live-feed-created:' || lf.id::text,
    COALESCE(lf.opened_at, lf.updated_at, lf.created_at)
FROM lead_management.live_feed AS lf
ON CONFLICT (dedupe_key) DO NOTHING;

COMMIT;
