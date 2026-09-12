"""Prometheus metric declarations shared by application components."""

from prometheus_client import Counter, Gauge, Histogram, Info

APP_INFO = Info("ecusa_lead_engine", "ECUSA Lead Engine build information")
HTTP_HEALTH_REQUESTS = Counter(
    "ecusa_lead_engine_health_requests_total",
    "Number of health endpoint requests.",
)
DELIVERY_ATTEMPTS = Counter(
    "ecusa_lead_engine_delivery_attempts_total",
    "Number of .NET prospect delivery attempts.",
)
DELIVERY_SUCCESSES = Counter(
    "ecusa_lead_engine_delivery_successes_total",
    "Number of prospects accepted by .NET.",
)
DELIVERY_RETRIES = Counter(
    "ecusa_lead_engine_delivery_retries_total",
    "Number of durable delivery retries scheduled.",
)
DELIVERY_TERMINAL_FAILURES = Counter(
    "ecusa_lead_engine_delivery_terminal_failures_total",
    "Number of delivery attempts ending in durable terminal failure.",
)
DELIVERY_STALE_RECOVERIES = Counter(
    "ecusa_lead_engine_delivery_stale_recoveries_total",
    "Number of stale delivering claims recovered.",
)
DELIVERY_LATENCY = Histogram(
    "ecusa_lead_engine_delivery_latency_seconds",
    "Duration of .NET prospect delivery requests.",
)
CONVERSATION_MESSAGES = Counter(
    "ecusa_lead_engine_conversation_messages_total",
    "Number of new conversational messages processed.",
)
CONVERSATION_PARSE_FAILURES = Counter(
    "ecusa_lead_engine_conversation_parse_failures_total",
    "Number of conversational intent parsing failures.",
)
CONVERSATION_CLARIFICATIONS = Counter(
    "ecusa_lead_engine_conversation_clarifications_total",
    "Number of conversational turns requiring clarification.",
)
CONVERSATION_LOCATION_FAILURES = Counter(
    "ecusa_lead_engine_conversation_location_failures_total",
    "Number of ambiguous or unknown location resolutions.",
)
CONVERSATION_CONFIRMED_JOBS = Counter(
    "ecusa_lead_engine_conversation_confirmed_jobs_total",
    "Number of jobs created after conversational confirmation.",
)
CONVERSATION_REPLAY_HITS = Counter(
    "ecusa_lead_engine_conversation_replay_hits_total",
    "Number of idempotent conversational message replays.",
)
JOB_CLAIMS = Counter(
    "ecusa_lead_engine_job_claims_total",
    "Number of durable scrape jobs claimed for bounded execution.",
)
JOB_OUTCOMES = Counter(
    "ecusa_lead_engine_job_outcomes_total",
    "Number of terminal job outcomes.",
    ["status"],
)
ACTIVE_JOB_PASSES = Gauge(
    "ecusa_lead_engine_active_job_passes",
    "Number of bounded coordinator passes currently executing.",
)
JOB_PASS_DURATION = Histogram(
    "ecusa_lead_engine_job_pass_duration_seconds",
    "Duration of one bounded job coordinator pass.",
)
DISCOVERY_TO_FILTER_MS = Histogram(
    "ecusa_lead_engine_discovery_to_filter_ms",
    "Milliseconds from durable candidate discovery to its filtering decision.",
    buckets=(10, 50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 30_000, 60_000),
)
FILTER_DURATION_MS = Histogram(
    "ecusa_lead_engine_filter_duration_ms",
    "Milliseconds required to decide one bounded filtering batch.",
    buckets=(10, 50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 30_000),
)
FILTER_TO_HOMEPAGE_MS = Histogram(
    "ecusa_lead_engine_filter_to_homepage_ms",
    "Milliseconds from a durable filter decision to homepage crawling.",
    buckets=(10, 50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 30_000),
)
HOMEPAGE_FETCH_MS = Histogram(
    "ecusa_lead_engine_homepage_fetch_ms",
    "Milliseconds spent fetching a candidate homepage.",
    buckets=(50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 20_000),
)
HOMEPAGE_TO_VERIFICATION_MS = Histogram(
    "ecusa_lead_engine_homepage_to_verification_ms",
    "Milliseconds from homepage response completion to the first email verification.",
    buckets=(1, 5, 10, 25, 50, 100, 250, 500, 1_000, 5_000, 15_000),
)
VERIFICATION_MS = Histogram(
    "ecusa_lead_engine_verification_ms",
    "Milliseconds spent applying strict email verification semantics.",
    buckets=(10, 50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 30_000),
)
VERIFIED_TO_RESERVATION_MS = Histogram(
    "ecusa_lead_engine_verified_to_reservation_ms",
    "Milliseconds from durable verification to atomic reservation completion.",
    buckets=(1, 5, 10, 25, 50, 100, 250, 500, 1_000, 5_000),
)
RESERVATION_TO_DELIVERY_MS = Histogram(
    "ecusa_lead_engine_reservation_to_delivery_ms",
    "Milliseconds from a reservation wave to immediate delivery completion.",
    buckets=(1, 10, 50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 30_000),
)
TIME_TO_FIRST_VERIFIED_MS = Histogram(
    "ecusa_lead_engine_time_to_first_verified_ms",
    "Milliseconds from job start to its first strictly verified candidate.",
    buckets=(1_000, 5_000, 10_000, 20_000, 30_000, 60_000, 120_000, 300_000),
)
TIME_TO_FIRST_DELIVERED_MS = Histogram(
    "ecusa_lead_engine_time_to_first_delivered_ms",
    "Milliseconds from job start to its first successfully delivered candidate.",
    buckets=(1_000, 5_000, 10_000, 20_000, 30_000, 60_000, 120_000, 300_000),
)
CRAWL_PAGES = Histogram(
    "ecusa_lead_engine_crawl_pages_attempted",
    "HTML pages attempted per candidate crawl.",
    buckets=(1, 2, 3, 4, 6, 8, 12, 16, 25),
)
CRAWL_DURATION = Histogram(
    "ecusa_lead_engine_crawl_duration_seconds",
    "Duration of one candidate direct-HTTP crawl.",
)
CRAWL_HOMEPAGE_EMAIL_HITS = Counter(
    "ecusa_lead_engine_crawl_homepage_email_hits_total",
    "Candidate crawls whose homepage contained an email candidate.",
)
CRAWL_EARLY_STOPS = Counter(
    "ecusa_lead_engine_crawl_verified_early_stops_total",
    "Candidate crawls stopped as soon as a discovered email verified.",
)
CRAWL_BROWSER_FALLBACKS = Counter(
    "ecusa_lead_engine_crawl_browser_fallbacks_total",
    "Candidate crawls routed to browser fallback after unusable direct HTML.",
)
CRAWL_STAGE_USAGE = Counter(
    "ecusa_lead_engine_crawl_stage_reached_total",
    "Highest legacy-parity crawl stage reached by candidate crawls.",
    ["stage"],
)
CRAWL_STAGE_VERIFIED_STOPS = Counter(
    "ecusa_lead_engine_crawl_stage_verified_stops_total",
    "Verified branch-selected emails by highest legacy-parity crawl stage reached.",
    ["stage"],
)
