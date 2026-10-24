SET XACT_ABORT ON;
BEGIN TRANSACTION;

UPDATE lead_management.campaign_messages
SET error_message=NULL,updated_at=SYSUTCDATETIME()
WHERE status='pending'
  AND error_message=N'Sending mailbox credentials could not be decrypted. Reconnect the mailbox before resuming.';

COMMIT TRANSACTION;
