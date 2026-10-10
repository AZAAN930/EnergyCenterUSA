SET XACT_ABORT ON;
BEGIN TRANSACTION;

EXEC sys.sp_set_session_context @key=N'app.actor', @value=N'Campaign status migration';

UPDATE prospect
SET status=CASE WHEN campaign.first_opened_at IS NULL THEN 'Email Sent' ELSE 'Email Opened' END,
    opened_at=COALESCE(prospect.opened_at,campaign.first_opened_at),
    updated_at=SYSUTCDATETIME()
FROM lead_management.prospects prospect
CROSS APPLY (
    SELECT MIN(CASE WHEN tracking.event_type='open' THEN tracking.occurred_at END) AS first_opened_at
    FROM lead_management.campaign_enrollments enrollment
    JOIN lead_management.campaign_messages message
      ON message.company_id=enrollment.company_id AND message.enrollment_id=enrollment.id
    LEFT JOIN lead_management.campaign_tracking_events tracking
      ON tracking.company_id=message.company_id AND tracking.message_id=message.id
    WHERE enrollment.company_id=prospect.company_id
      AND enrollment.prospect_id=prospect.id
      AND message.status='sent'
    HAVING COUNT_BIG(message.id)>0
) campaign
WHERE prospect.status='Queued'
   OR (prospect.status='Email Sent' AND campaign.first_opened_at IS NOT NULL);

COMMIT TRANSACTION;
