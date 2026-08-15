BEGIN;

CREATE INDEX IF NOT EXISTS ix_live_feed_opened_at
    ON lead_management.live_feed (opened_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS ix_live_feed_created_at
    ON lead_management.live_feed (created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS ix_prospects_updated_at
    ON lead_management.prospects (updated_at DESC, id DESC);

COMMIT;
