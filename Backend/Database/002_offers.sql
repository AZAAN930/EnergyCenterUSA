SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF NOT EXISTS (SELECT 1 FROM auth.modules WHERE code = 'offers')
    INSERT INTO auth.modules(code,name,sort_order) VALUES('offers','Offers',3);

IF OBJECT_ID('lead_management.offers', 'U') IS NULL
BEGIN
    CREATE TABLE lead_management.offers(
        id bigint IDENTITY(1,1) PRIMARY KEY,
        name nvarchar(200) NOT NULL,
        email_subject nvarchar(500) NOT NULL,
        email_body nvarchar(max) NOT NULL,
        is_active bit NOT NULL DEFAULT 1,
        created_by nvarchar(200) NOT NULL,
        created_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
        updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME()
    );
    CREATE INDEX IX_offers_created ON lead_management.offers(created_at DESC,id DESC);
    CREATE INDEX IX_offers_active ON lead_management.offers(is_active,created_at DESC);
END;

COMMIT TRANSACTION;
