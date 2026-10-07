IF OBJECT_ID('auth.refresh_sessions', 'U') IS NULL
BEGIN
    CREATE TABLE auth.refresh_sessions
    (
        id uniqueidentifier NOT NULL PRIMARY KEY,
        user_id uniqueidentifier NOT NULL,
        token_hash binary(32) NOT NULL,
        created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
        expires_at datetimeoffset NOT NULL,
        idle_expires_at datetimeoffset NOT NULL,
        revoked_at datetimeoffset NULL,
        replaced_by uniqueidentifier NULL,
        CONSTRAINT FK_refresh_sessions_user FOREIGN KEY (user_id) REFERENCES auth.users(id)
    );
    CREATE UNIQUE INDEX UX_refresh_sessions_token_hash ON auth.refresh_sessions(token_hash);
    CREATE INDEX IX_refresh_sessions_user_active
        ON auth.refresh_sessions(user_id, revoked_at, expires_at, idle_expires_at);
END;
