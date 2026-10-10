SET NOCOUNT ON;

IF COL_LENGTH('auth.companies', 'logo_data_url') IS NULL
    ALTER TABLE auth.companies
    ADD logo_data_url nvarchar(max) NULL;

IF COL_LENGTH('auth.companies', 'dashboard_theme') IS NULL
    ALTER TABLE auth.companies
    ADD dashboard_theme varchar(10) NOT NULL
        CONSTRAINT DF_companies_dashboard_theme DEFAULT 'emerald';

EXEC sys.sp_executesql
    N'UPDATE auth.companies
      SET dashboard_theme = ''emerald''
      WHERE dashboard_theme IN (''light'', ''dark'');';