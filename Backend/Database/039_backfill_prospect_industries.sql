SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRANSACTION;

;WITH source_industries AS (
    SELECT prospect.id,
           LOWER(LTRIM(RTRIM(REPLACE(source_type.[value], '_', ' ')))) AS normalized_industry,
           LTRIM(RTRIM(source_type.[value])) AS original_industry
    FROM lead_management.prospects AS prospect
    INNER JOIN lead_scraper.jobs AS job
        ON job.id = prospect.source_job_id
       AND job.company_id = prospect.company_id
    CROSS APPLY (
        SELECT TOP (1) typed.[value]
        FROM OPENJSON(CASE WHEN ISJSON(job.business_types) = 1 THEN job.business_types ELSE '[]' END) AS typed
        WHERE NULLIF(LTRIM(RTRIM(typed.[value])), '') IS NOT NULL
          AND LOWER(LTRIM(RTRIM(typed.[value]))) NOT IN (
              'all', 'all types', 'business', 'businesses', 'commercial business',
              'commercial businesses', 'company', 'companies', 'local business',
              'local businesses', 'small business', 'small businesses'
          )
        ORDER BY CONVERT(int, typed.[key])
    ) AS source_type
    WHERE (
        SELECT COUNT_BIG(*)
        FROM OPENJSON(CASE WHEN ISJSON(job.business_types) = 1 THEN job.business_types ELSE '[]' END) AS niche
        WHERE NULLIF(LTRIM(RTRIM(niche.[value])), '') IS NOT NULL
          AND LOWER(LTRIM(RTRIM(niche.[value]))) NOT IN (
              'all', 'all types', 'business', 'businesses', 'commercial business',
              'commercial businesses', 'company', 'companies', 'local business',
              'local businesses', 'small business', 'small businesses'
          )
    ) = 1
      AND LOWER(LTRIM(RTRIM(REPLACE(COALESCE(prospect.type, ''), '_', ' ')))) IN (
        '', 'undefined', 'unknown', 'other', 'service', 'services', 'consultant',
        'point of interest', 'general contractor', 'finance', 'establishment'
    )
), canonical_industries AS (
    SELECT id,
           CASE normalized_industry
               WHEN 'energy brokers' THEN 'Energy Broker'
               WHEN 'energy broker' THEN 'Energy Broker'
               WHEN 'hvac companies' THEN 'HVAC'
               WHEN 'hvac company' THEN 'HVAC'
               WHEN 'hvac contractors' THEN 'HVAC'
               WHEN 'hvac contractor' THEN 'HVAC'
               WHEN 'plumbers' THEN 'Plumber'
               WHEN 'electricians' THEN 'Electrician'
               WHEN 'roofers' THEN 'Roofer'
               WHEN 'restaurants' THEN 'Restaurant'
               WHEN 'bakeries' THEN 'Bakery'
               WHEN 'laundromats' THEN 'Laundromat'
               WHEN 'grocery stores' THEN 'Grocery Store'
               WHEN 'dentists' THEN 'Dentist'
               WHEN 'optometrists' THEN 'Optometrist'
               WHEN 'real estate agencies' THEN 'Real Estate'
               WHEN 'salons' THEN 'Salon'
               ELSE LEFT(original_industry, 100)
           END AS industry
    FROM source_industries
)
UPDATE prospect
SET type = canonical.industry,
    updated_at = SYSUTCDATETIME()
FROM lead_management.prospects AS prospect
INNER JOIN canonical_industries AS canonical ON canonical.id = prospect.id
WHERE NULLIF(LTRIM(RTRIM(canonical.industry)), '') IS NOT NULL
  AND COALESCE(prospect.type, '') <> canonical.industry;

COMMIT TRANSACTION;