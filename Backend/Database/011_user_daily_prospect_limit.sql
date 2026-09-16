SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF COL_LENGTH('auth.users', 'daily_prospect_limit') IS NULL
BEGIN
    ALTER TABLE auth.users
        ADD daily_prospect_limit int NULL;
END;

IF OBJECT_ID('auth.CK_users_daily_prospect_limit', 'C') IS NULL
BEGIN
    EXEC('
        ALTER TABLE auth.users
            ADD CONSTRAINT CK_users_daily_prospect_limit
                CHECK (daily_prospect_limit IS NULL OR daily_prospect_limit BETWEEN 1 AND 100000);
    ');
END;

COMMIT;
