BEGIN;

CREATE SCHEMA IF NOT EXISTS app_config;

CREATE TABLE IF NOT EXISTS app_config.background_services (
    code varchar(50) PRIMARY KEY,
    name varchar(100) NOT NULL,
    webhook_url text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid REFERENCES auth.users(id) ON DELETE SET NULL,
    CONSTRAINT background_services_code_format_check
        CHECK (code ~ '^[a-z][a-z0-9_]*$'),
    CONSTRAINT background_services_webhook_url_length_check
        CHECK (length(webhook_url) BETWEEN 1 AND 2048)
);

INSERT INTO app_config.background_services (code, name, webhook_url) VALUES
    ('scraper', 'Scraper Service', 'https://n8n.scalecarepros.com/webhook/Scraper'),
    ('send_email', 'Send Email Service', 'https://n8n.scalecarepros.com/webhook/SendEmail')
ON CONFLICT (code) DO NOTHING;

COMMIT;
