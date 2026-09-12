-- A failed attempt can leave the schema-bound migration helpers behind. Remove
-- them in dependency order before recreating them. A successful run removes
-- these helpers at the end, so this is also safe on subsequent runs.
IF OBJECT_ID('lead_management.fn_normalize_prospect_email', 'FN') IS NOT NULL
    DROP FUNCTION lead_management.fn_normalize_prospect_email;
IF OBJECT_ID('lead_management.fn_punycode_label', 'FN') IS NOT NULL
    DROP FUNCTION lead_management.fn_punycode_label;
IF OBJECT_ID('lead_management.fn_trim_prospect_email', 'FN') IS NOT NULL
    DROP FUNCTION lead_management.fn_trim_prospect_email;
GO

SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET QUOTED_IDENTIFIER ON;
SET NUMERIC_ROUNDABORT OFF;
GO

CREATE OR ALTER FUNCTION lead_management.fn_trim_prospect_email(@value nvarchar(4000))
RETURNS nvarchar(4000)
WITH SCHEMABINDING
AS
BEGIN
    IF @value IS NULL RETURN NULL;

    DECLARE @result nvarchar(4000) = @value;
    DECLARE @codepoint int;

    WHILE DATALENGTH(@result) > 0
    BEGIN
        SET @codepoint = UNICODE(SUBSTRING(@result, 1, 1));
        IF @codepoint NOT IN (9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8232,8233,8239,8287,12288) BREAK;
        SET @result = SUBSTRING(@result, 2, 4000);
    END;

    WHILE DATALENGTH(@result) > 0
    BEGIN
        SET @codepoint = UNICODE(SUBSTRING(@result, DATALENGTH(@result) / 2, 1));
        IF @codepoint NOT IN (9,10,11,12,13,32,133,160,5760,8192,8193,8194,8195,8196,8197,8198,8199,8200,8201,8202,8232,8233,8239,8287,12288) BREAK;
        SET @result = SUBSTRING(@result, 1, (DATALENGTH(@result) / 2) - 1);
    END;

    RETURN @result;
END;
GO

CREATE OR ALTER FUNCTION lead_management.fn_punycode_label(@value nvarchar(63))
RETURNS varchar(63)
WITH SCHEMABINDING
AS
BEGIN
    IF @value IS NULL OR LEN(@value) = 0 RETURN NULL;

    DECLARE @input nvarchar(63) = LOWER(@value COLLATE Latin1_General_100_CI_AS_SC);
    DECLARE @length int = LEN(@input);
    DECLARE @output varchar(256) = '';
    DECLARE @position int = 1;
    DECLARE @codepoint int;
    DECLARE @basicCount int = 0;

    IF @length > 63 OR LEFT(@input, 1) = N'-' OR RIGHT(@input, 1) = N'-' RETURN NULL;

    WHILE @position <= @length
    BEGIN
        SET @codepoint = UNICODE(SUBSTRING(@input, @position, 1));
        IF @codepoint < 128
        BEGIN
            IF NOT ((@codepoint BETWEEN 48 AND 57) OR (@codepoint BETWEEN 97 AND 122) OR @codepoint = 45) RETURN NULL;
            SET @output += CHAR(@codepoint);
            SET @basicCount += 1;
        END;
        ELSE IF @codepoint < 160 RETURN NULL;
        SET @position += 1;
    END;

    IF @basicCount = @length RETURN @output;
    IF @basicCount > 0 SET @output += '-';

    DECLARE @handled int = @basicCount;
    DECLARE @n bigint = 128;
    DECLARE @delta bigint = 0;
    DECLARE @bias bigint = 72;
    DECLARE @minimum bigint;
    DECLARE @q bigint;
    DECLARE @k bigint;
    DECLARE @threshold bigint;
    DECLARE @digit int;
    DECLARE @firstTime bit;
    DECLARE @adapted bigint;

    WHILE @handled < @length
    BEGIN
        SET @minimum = 1114112;
        SET @position = 1;
        WHILE @position <= @length
        BEGIN
            SET @codepoint = UNICODE(SUBSTRING(@input, @position, 1));
            IF @codepoint >= @n AND @codepoint < @minimum SET @minimum = @codepoint;
            SET @position += 1;
        END;

        IF @minimum = 1114112 RETURN NULL;
        SET @delta += (@minimum - @n) * (@handled + 1);
        SET @n = @minimum;
        SET @position = 1;

        WHILE @position <= @length
        BEGIN
            SET @codepoint = UNICODE(SUBSTRING(@input, @position, 1));
            IF @codepoint < @n SET @delta += 1;
            IF @codepoint = @n
            BEGIN
                SET @q = @delta;
                SET @k = 36;
                WHILE 1 = 1
                BEGIN
                    SET @threshold = CASE WHEN @k <= @bias THEN 1 WHEN @k >= @bias + 26 THEN 26 ELSE @k - @bias END;
                    IF @q < @threshold BREAK;
                    SET @digit = CONVERT(int, @threshold + ((@q - @threshold) % (36 - @threshold)));
                    SET @output += CHAR(CASE WHEN @digit < 26 THEN @digit + 97 ELSE @digit + 22 END);
                    IF LEN(@output) > 59 RETURN NULL;
                    SET @q = (@q - @threshold) / (36 - @threshold);
                    SET @k += 36;
                END;

                SET @digit = CONVERT(int, @q);
                SET @output += CHAR(CASE WHEN @digit < 26 THEN @digit + 97 ELSE @digit + 22 END);
                IF LEN(@output) > 59 RETURN NULL;

                SET @firstTime = CASE WHEN @handled = @basicCount THEN 1 ELSE 0 END;
                SET @adapted = @delta / CASE WHEN @firstTime = 1 THEN 700 ELSE 2 END;
                SET @adapted += @adapted / (@handled + 1);
                SET @k = 0;
                WHILE @adapted > 455
                BEGIN
                    SET @adapted /= 35;
                    SET @k += 36;
                END;
                SET @bias = @k + ((36 * @adapted) / (@adapted + 38));
                SET @delta = 0;
                SET @handled += 1;
            END;
            SET @position += 1;
        END;

        SET @delta += 1;
        SET @n += 1;
    END;

    IF LEN(@output) > 59 RETURN NULL;
    RETURN 'xn--' + @output;
END;
GO

CREATE OR ALTER FUNCTION lead_management.fn_normalize_prospect_email(@email nvarchar(4000))
RETURNS varchar(320)
WITH SCHEMABINDING
AS
BEGIN
    DECLARE @value nvarchar(4000) = lead_management.fn_trim_prospect_email(@email);
    IF @value IS NULL OR @value = N'' RETURN NULL;

    DECLARE @at int = CHARINDEX(N'@', @value);
    IF @at <= 1 OR @at <> LEN(@value) - CHARINDEX(N'@', REVERSE(@value)) + 1 OR @at = LEN(@value) RETURN NULL;

    DECLARE @mailbox nvarchar(320) = LEFT(@value, @at - 1);
    DECLARE @domain nvarchar(320) = REPLACE(REPLACE(REPLACE(SUBSTRING(@value, @at + 1, 320), NCHAR(12290), N'.'), NCHAR(65294), N'.'), NCHAR(65377), N'.');
    IF LEN(@mailbox) > 64 OR LEFT(@mailbox, 1) = N'.' OR RIGHT(@mailbox, 1) = N'.' OR @mailbox LIKE N'%..%' RETURN NULL;

    DECLARE @mailboxPosition int = 1;
    DECLARE @mailboxCodepoint int;
    WHILE @mailboxPosition <= LEN(@mailbox)
    BEGIN
        SET @mailboxCodepoint = UNICODE(SUBSTRING(@mailbox, @mailboxPosition, 1));
        IF NOT (
            (@mailboxCodepoint BETWEEN 48 AND 57)
            OR (@mailboxCodepoint BETWEEN 65 AND 90)
            OR (@mailboxCodepoint BETWEEN 97 AND 122)
            OR @mailboxCodepoint IN (33,35,36,37,38,39,42,43,45,46,47,61,63,94,95,96,123,124,125,126))
            RETURN NULL;
        SET @mailboxPosition += 1;
    END;

    DECLARE @asciiDomain varchar(253) = '';
    DECLARE @start int = 1;
    DECLARE @dot int;
    DECLARE @label nvarchar(63);
    DECLARE @asciiLabel varchar(63);

    WHILE @start <= LEN(@domain) + 1
    BEGIN
        SET @dot = CHARINDEX(N'.', @domain, @start);
        IF @dot = 0 SET @dot = LEN(@domain) + 1;
        SET @label = SUBSTRING(@domain, @start, @dot - @start);
        SET @asciiLabel = lead_management.fn_punycode_label(@label);
        IF @asciiLabel IS NULL RETURN NULL;
        SET @asciiDomain += CASE WHEN @asciiDomain = '' THEN '' ELSE '.' END + @asciiLabel;
        IF LEN(@asciiDomain) > 253 RETURN NULL;
        IF @dot > LEN(@domain) BREAK;
        SET @start = @dot + 1;
    END;

    DECLARE @normalized varchar(320) = LOWER(CONVERT(varchar(64), @mailbox)) + '@' + @asciiDomain;
    IF LEN(@normalized) > 320 RETURN NULL;
    RETURN @normalized;
END;
GO

IF ISNULL(lead_management.fn_normalize_prospect_email(N'idempotency-test@example.com'), '<NULL>') <> 'idempotency-test@example.com'
    OR ISNULL(lead_management.fn_normalize_prospect_email(N'phase10-delivery-smoke+997a480c38534a1e8452a514d2717dd4@example.com'), '<NULL>') <> 'phase10-delivery-smoke+997a480c38534a1e8452a514d2717dd4@example.com'
    OR ISNULL(lead_management.fn_normalize_prospect_email(N' Sales@EXAMPLE.com '), '<NULL>') <> 'sales@example.com'
    OR ISNULL(lead_management.fn_normalize_prospect_email(N'info@bücher.de'), '<NULL>') <> 'info@xn--bcher-kva.de'
BEGIN
    THROW 51006, 'Migration 007 stopped: its email-normalization self-check failed before any schema or data change.', 1;
END;
GO

BEGIN TRY
    BEGIN TRANSACTION;

    IF COL_LENGTH('lead_management.prospects', 'normalized_email') IS NULL
    BEGIN
        ALTER TABLE lead_management.prospects
            ADD normalized_email varchar(320) COLLATE Latin1_General_100_CI_AS NULL;
    END;

    EXEC sys.sp_executesql N'
        UPDATE lead_management.prospects
        SET email = NULL,
            normalized_email = NULL
        WHERE email IS NOT NULL
          AND lead_management.fn_trim_prospect_email(email) = N'''';
    ';

    IF EXISTS (
        SELECT 1
        FROM lead_management.prospects
        WHERE email IS NOT NULL
          AND lead_management.fn_normalize_prospect_email(email) IS NULL)
    BEGIN
        SELECT id, display_id, email, 'Email cannot be normalized safely.' AS migration_error
        FROM lead_management.prospects
        WHERE email IS NOT NULL
          AND lead_management.fn_normalize_prospect_email(email) IS NULL
        ORDER BY id;
        THROW 51007, 'Migration 007 stopped: correct the reported invalid prospect emails, then rerun the migration.', 1;
    END;

    EXEC sys.sp_executesql N'
        UPDATE lead_management.prospects
        SET normalized_email = lead_management.fn_normalize_prospect_email(email),
            email = lead_management.fn_normalize_prospect_email(email)
        WHERE email IS NOT NULL;

        IF EXISTS (
            SELECT normalized_email
            FROM lead_management.prospects
            WHERE normalized_email IS NOT NULL
            GROUP BY normalized_email
            HAVING COUNT_BIG(*) > 1)
        BEGIN
            SELECT normalized_email, COUNT_BIG(*) AS collision_count,
                   STRING_AGG(CONVERT(varchar(max), display_id), '', '') WITHIN GROUP (ORDER BY display_id) AS prospect_display_ids
            FROM lead_management.prospects
            WHERE normalized_email IS NOT NULL
            GROUP BY normalized_email
            HAVING COUNT_BIG(*) > 1
            ORDER BY normalized_email;
            THROW 51008, ''Migration 007 stopped: resolve the reported normalized-email collisions, then rerun the migration.'', 1;
        END;
    ';

    IF NOT EXISTS (
        SELECT 1 FROM sys.check_constraints
        WHERE parent_object_id = OBJECT_ID('lead_management.prospects')
          AND name = 'CK_prospects_normalized_email')
    BEGIN
        EXEC sys.sp_executesql N'
            ALTER TABLE lead_management.prospects WITH CHECK
                ADD CONSTRAINT CK_prospects_normalized_email CHECK (
                    (email IS NULL AND normalized_email IS NULL)
                    OR (email IS NOT NULL
                        AND normalized_email IS NOT NULL
                        AND normalized_email COLLATE Latin1_General_100_BIN2
                            = email COLLATE Latin1_General_100_BIN2
                        AND normalized_email COLLATE Latin1_General_100_BIN2
                            = LOWER(normalized_email) COLLATE Latin1_General_100_BIN2
                        AND normalized_email COLLATE Latin1_General_100_BIN2
                            NOT LIKE ''%[^!-~]%'' COLLATE Latin1_General_100_BIN2));
        ';
    END;

    IF NOT EXISTS (
        SELECT 1 FROM sys.indexes
        WHERE object_id = OBJECT_ID('lead_management.prospects')
          AND name = 'UX_prospects_normalized_email')
    BEGIN
        EXEC sys.sp_executesql N'
            CREATE UNIQUE INDEX UX_prospects_normalized_email
                ON lead_management.prospects(normalized_email)
                WHERE normalized_email IS NOT NULL;
        ';
    END;

    COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
GO

-- The application owns normalization after backfill; these migration-only
-- helpers must not become permanent dependencies.
DROP FUNCTION lead_management.fn_normalize_prospect_email;
DROP FUNCTION lead_management.fn_punycode_label;
DROP FUNCTION lead_management.fn_trim_prospect_email;
GO
