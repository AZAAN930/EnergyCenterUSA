-- Complete, idempotent EnergyCenterUSA application schema.
-- Database creation is handled by bootstrap_db.py because CREATE DATABASE
-- cannot run inside a transaction.

CREATE TABLE IF NOT EXISTS scrape_runs (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT UNIQUE NOT NULL,
    business_type TEXT,
    zip_code TEXT,
    requested_leads INTEGER,
    valid_leads_found INTEGER NOT NULL DEFAULT 0,
    rejected_count INTEGER NOT NULL DEFAULT 0,
    already_existing_count INTEGER NOT NULL DEFAULT 0,
    pages_scraped INTEGER NOT NULL DEFAULT 0,
    run_datetime TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS leads (
    id BIGSERIAL PRIMARY KEY,
    business_name TEXT NOT NULL,
    phone TEXT,
    email TEXT,
    website TEXT,
    address TEXT,
    rating NUMERIC(4,1),
    reviews INTEGER,
    business_type TEXT,
    zip_code TEXT,
    source_url TEXT,
    email_source TEXT,
    email_confidence INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'contacted', 'qualified', 'closed')),
    run_id TEXT REFERENCES scrape_runs(run_id) ON DELETE SET NULL,
    scraped_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS rejected_leads (
    id BIGSERIAL PRIMARY KEY,
    business_name TEXT,
    phone TEXT,
    email TEXT,
    website TEXT,
    address TEXT,
    rating NUMERIC(4,1),
    reviews INTEGER,
    business_type TEXT,
    zip_code TEXT,
    source_url TEXT,
    email_source TEXT,
    email_confidence INTEGER NOT NULL DEFAULT 0,
    rejection_reason TEXT,
    run_id TEXT REFERENCES scrape_runs(run_id) ON DELETE SET NULL,
    scraped_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    email VARCHAR(100) UNIQUE,
    role VARCHAR(20) NOT NULL DEFAULT 'sales_rep'
        CHECK (role IN ('admin', 'manager', 'sales_rep')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS app_settings (
    setting_key VARCHAR(100) PRIMARY KEY,
    setting_value TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_leads_email ON leads(email);
CREATE INDEX IF NOT EXISTS idx_leads_business_name ON leads(business_name);
CREATE INDEX IF NOT EXISTS idx_leads_zip ON leads(zip_code);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS idx_leads_run_id ON leads(run_id);
CREATE INDEX IF NOT EXISTS idx_rejected_run_id ON rejected_leads(run_id);
