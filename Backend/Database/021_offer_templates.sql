SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF EXISTS (
    SELECT 1
    FROM sys.indexes
    WHERE name = 'UX_offers_company'
      AND object_id = OBJECT_ID('lead_management.offers')
)
    DROP INDEX UX_offers_company ON lead_management.offers;

;WITH active_offers AS (
    SELECT
        id,
        ROW_NUMBER() OVER (
            PARTITION BY company_id
            ORDER BY updated_at DESC, id DESC
        ) AS active_order
    FROM lead_management.offers
    WHERE is_active = 1
)
UPDATE offers
SET is_active = 0,
    updated_at = SYSUTCDATETIME()
FROM lead_management.offers offers
INNER JOIN active_offers ON active_offers.id = offers.id
WHERE active_offers.active_order > 1;

IF NOT EXISTS (
    SELECT 1
    FROM sys.indexes
    WHERE name = 'UX_offers_company_active'
      AND object_id = OBJECT_ID('lead_management.offers')
)
    CREATE UNIQUE INDEX UX_offers_company_active
        ON lead_management.offers(company_id)
        WHERE is_active = 1;

COMMIT TRANSACTION;
