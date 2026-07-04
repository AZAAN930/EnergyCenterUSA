-- Create the posgress user if not exists
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'posgress') THEN
    CREATE USER posgress WITH PASSWORD 'enteries';
  END IF;
END
$$;

GRANT ALL PRIVILEGES ON DATABASE "EnergycenterUSA" TO posgress;
GRANT ALL ON SCHEMA public TO posgress;

-- ────────────────────────────────────────────────────────────
-- Table 1: scrape_runs — audit log of every scraping session
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS scrape_runs (
    id                      SERIAL PRIMARY KEY,
    run_id                  TEXT UNIQUE NOT NULL,
    business_type           TEXT,
    zip_code                TEXT,
    requested_leads         INTEGER,
    valid_leads_found       INTEGER DEFAULT 0,
    rejected_count          INTEGER DEFAULT 0,
    already_existing_count  INTEGER DEFAULT 0,
    pages_scraped           INTEGER DEFAULT 0,
    run_datetime            TIMESTAMP DEFAULT NOW()
);

-- ────────────────────────────────────────────────────────────
-- Table 2: leads — valid scraped businesses (main CRM table)
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS leads (
    id                SERIAL PRIMARY KEY,
    business_name     TEXT NOT NULL,
    phone             TEXT,
    email             TEXT,
    website           TEXT,
    address           TEXT,
    rating            NUMERIC(4,1),
    reviews           INTEGER,
    business_type     TEXT,
    zip_code          TEXT,
    source_url        TEXT,
    email_source      TEXT,
    email_confidence  INTEGER DEFAULT 0,
    status            TEXT DEFAULT 'new',
    run_id            TEXT REFERENCES scrape_runs(run_id) ON DELETE SET NULL,
    scraped_at        TIMESTAMP,
    created_at        TIMESTAMP DEFAULT NOW()
);

-- ────────────────────────────────────────────────────────────
-- Table 3: rejected_leads — leads that failed validation
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rejected_leads (
    id                SERIAL PRIMARY KEY,
    business_name     TEXT,
    phone             TEXT,
    email             TEXT,
    website           TEXT,
    address           TEXT,
    rating            NUMERIC(4,1),
    reviews           INTEGER,
    business_type     TEXT,
    zip_code          TEXT,
    source_url        TEXT,
    email_source      TEXT,
    email_confidence  INTEGER DEFAULT 0,
    rejection_reason  TEXT,
    run_id            TEXT REFERENCES scrape_runs(run_id) ON DELETE SET NULL,
    scraped_at        TIMESTAMP,
    created_at        TIMESTAMP DEFAULT NOW()
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_leads_email ON leads(email);
CREATE INDEX IF NOT EXISTS idx_leads_business_name ON leads(business_name);
CREATE INDEX IF NOT EXISTS idx_leads_zip ON leads(zip_code);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS idx_leads_run_id ON leads(run_id);
CREATE INDEX IF NOT EXISTS idx_rejected_run_id ON rejected_leads(run_id);

-- Grant table permissions to posgress user
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO posgress;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO posgress;
