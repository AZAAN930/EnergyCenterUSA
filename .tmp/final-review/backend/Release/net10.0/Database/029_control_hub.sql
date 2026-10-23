SET NOCOUNT ON;

IF COL_LENGTH('auth.companies', 'plan_code') IS NULL
    ALTER TABLE auth.companies ADD plan_code varchar(20) NOT NULL
        CONSTRAINT DF_companies_plan_code DEFAULT 'growth';
IF COL_LENGTH('auth.companies', 'daily_email_limit') IS NULL
    ALTER TABLE auth.companies ADD daily_email_limit int NOT NULL
        CONSTRAINT DF_companies_daily_email_limit DEFAULT 5000;
IF COL_LENGTH('auth.companies', 'daily_lead_limit') IS NULL
    ALTER TABLE auth.companies ADD daily_lead_limit int NOT NULL
        CONSTRAINT DF_companies_daily_lead_limit DEFAULT 2500;
IF COL_LENGTH('app_config.mailpool_mailboxes', 'daily_sending_limit') IS NULL
    ALTER TABLE app_config.mailpool_mailboxes ADD daily_sending_limit int NOT NULL
        CONSTRAINT DF_mailpool_mailboxes_daily_sending_limit DEFAULT 500;
