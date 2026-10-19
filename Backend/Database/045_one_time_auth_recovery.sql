SET NOCOUNT ON;

IF OBJECT_ID('auth.credential_recoveries', 'U') IS NULL
BEGIN
    CREATE TABLE auth.credential_recoveries(
        ticket_hash char(64) NOT NULL PRIMARY KEY,
        user_id uniqueidentifier NOT NULL REFERENCES auth.users(id),
        applied_at datetimeoffset NOT NULL CONSTRAINT DF_credential_recoveries_applied_at DEFAULT SYSUTCDATETIME()
    );
END;
