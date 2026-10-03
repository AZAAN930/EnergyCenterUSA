SET XACT_ABORT ON;
BEGIN TRANSACTION;

;WITH ranked AS (
    SELECT id, ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY updated_at DESC, id DESC) AS row_number
    FROM lead_management.offers
)
DELETE FROM ranked WHERE row_number > 1;

UPDATE lead_management.offers
SET name = N'Workspace email offer',
    is_active = 1,
    approval_status = 'Approved',
    reviewed_by = NULL,
    reviewed_at = NULL,
    review_reason = NULL;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'UX_offers_company' AND object_id = OBJECT_ID('lead_management.offers'))
    CREATE UNIQUE INDEX UX_offers_company ON lead_management.offers(company_id);

COMMIT TRANSACTION;
