IF COL_LENGTH('lead_management.campaign_messages', 'sent_subject') IS NULL
    EXEC(N'ALTER TABLE lead_management.campaign_messages ADD sent_subject nvarchar(max) NULL;');
IF COL_LENGTH('lead_management.campaign_messages', 'sent_html_body') IS NULL
    EXEC(N'ALTER TABLE lead_management.campaign_messages ADD sent_html_body nvarchar(max) NULL;');

-- Older campaign sends predate snapshots. Populate empty snapshots from their
-- step content; the API resolves prospect tokens before displaying these rows.
EXEC sys.sp_executesql N'
UPDATE message
SET sent_subject = COALESCE(message.sent_subject, step.subject),
    sent_html_body = COALESCE(message.sent_html_body, step.html_body)
FROM lead_management.campaign_messages message
JOIN lead_management.campaign_steps step
  ON step.company_id=message.company_id AND step.id=message.step_id
WHERE message.status=''sent''
  AND (message.sent_subject IS NULL OR message.sent_html_body IS NULL);';
