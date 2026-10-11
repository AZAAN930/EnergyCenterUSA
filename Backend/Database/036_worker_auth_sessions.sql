SET NOCOUNT ON;
SET XACT_ABORT ON;

IF COL_LENGTH('auth.refresh_sessions', 'session_type') IS NULL
BEGIN
    ALTER TABLE auth.refresh_sessions
        ADD session_type varchar(20) NOT NULL
            CONSTRAINT DF_refresh_sessions_session_type DEFAULT 'interactive';
END;

IF NOT EXISTS
(
    SELECT 1
    FROM sys.check_constraints
    WHERE parent_object_id = OBJECT_ID('auth.refresh_sessions')
      AND name = 'CK_refresh_sessions_session_type'
)
BEGIN
    EXEC(N'
        ALTER TABLE auth.refresh_sessions WITH CHECK
            ADD CONSTRAINT CK_refresh_sessions_session_type
            CHECK (session_type IN (''interactive'', ''worker''));
    ');
END;
