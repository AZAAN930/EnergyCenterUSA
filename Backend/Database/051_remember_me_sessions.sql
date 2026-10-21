SET NOCOUNT ON;
SET XACT_ABORT ON;

IF COL_LENGTH('auth.refresh_sessions', 'remember_me') IS NULL
BEGIN
    ALTER TABLE auth.refresh_sessions
        ADD remember_me bit NOT NULL
            CONSTRAINT DF_refresh_sessions_remember_me DEFAULT 1;
END;
