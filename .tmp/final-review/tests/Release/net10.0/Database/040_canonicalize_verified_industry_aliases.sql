SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRANSACTION;

UPDATE prospect
SET type = CASE
        WHEN normalized.value IN (
            'energy broker', 'energy brokers', 'energy brokerage', 'energy brokerages',
            'energy brokerage company', 'energy brokerage companies'
        ) THEN 'Energy Broker'
        WHEN normalized.value IN ('insurance agency', 'insurance agencies') THEN 'Insurance Agency'
        ELSE prospect.type
    END,
    updated_at = SYSUTCDATETIME()
FROM lead_management.prospects AS prospect
CROSS APPLY (
    SELECT LOWER(LTRIM(RTRIM(REPLACE(COALESCE(prospect.type, ''), '_', ' ')))) AS value
) AS normalized
WHERE normalized.value IN (
    'energy broker', 'energy brokers', 'energy brokerage', 'energy brokerages',
    'energy brokerage company', 'energy brokerage companies',
    'insurance agency', 'insurance agencies'
)
AND prospect.type <> CASE
        WHEN normalized.value IN (
            'energy broker', 'energy brokers', 'energy brokerage', 'energy brokerages',
            'energy brokerage company', 'energy brokerage companies'
        ) THEN 'Energy Broker'
        ELSE 'Insurance Agency'
    END;

COMMIT TRANSACTION;