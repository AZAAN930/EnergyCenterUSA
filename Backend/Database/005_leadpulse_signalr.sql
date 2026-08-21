BEGIN;

CREATE OR REPLACE FUNCTION lead_management.notify_prospect_created()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    PERFORM pg_notify(
        'lead_management_prospect_created',
        json_build_object(
            'eventId', 'prospect-created:' || NEW.id,
            'recordId', NEW.id
        )::text
    );
    RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS trg_prospect_created_leadpulse
    ON lead_management.prospects;
CREATE TRIGGER trg_prospect_created_leadpulse
AFTER INSERT ON lead_management.prospects
FOR EACH ROW
EXECUTE FUNCTION lead_management.notify_prospect_created();

CREATE OR REPLACE FUNCTION lead_management.notify_live_feed_changed()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
DECLARE
    event_type text := CASE
        WHEN TG_OP = 'INSERT' THEN 'LiveFeedRecordCreated'
        ELSE 'LiveFeedRecordUpdated'
    END;
BEGIN
    PERFORM pg_notify(
        'lead_management_live_feed_changed',
        json_build_object(
            'eventId', 'live-feed:' || txid_current() || ':' || lower(TG_OP) || ':' || NEW.id,
            'eventType', event_type,
            'recordId', NEW.id
        )::text
    );
    RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS trg_live_feed_changed_leadpulse
    ON lead_management.live_feed;
CREATE TRIGGER trg_live_feed_changed_leadpulse
AFTER INSERT OR UPDATE ON lead_management.live_feed
FOR EACH ROW
EXECUTE FUNCTION lead_management.notify_live_feed_changed();

COMMIT;
