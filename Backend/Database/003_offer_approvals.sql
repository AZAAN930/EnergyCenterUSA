IF NOT EXISTS (SELECT 1 FROM auth.modules WHERE code='offer_approvals')
    INSERT INTO auth.modules(code,name,sort_order) VALUES('offer_approvals','Offer Approvals',4);

IF COL_LENGTH('lead_management.offers','approval_status') IS NULL
BEGIN
    ALTER TABLE lead_management.offers ADD
        approval_status varchar(20) NULL,
        reviewed_by nvarchar(200) NULL,
        reviewed_at datetimeoffset NULL,
        review_reason nvarchar(1000) NULL;
END;
GO

IF NOT EXISTS (SELECT 1 FROM sys.default_constraints WHERE name='DF_offers_approval_status')
BEGIN
    UPDATE lead_management.offers SET approval_status='Approved' WHERE approval_status IS NULL;
    ALTER TABLE lead_management.offers ALTER COLUMN approval_status varchar(20) NOT NULL;
    ALTER TABLE lead_management.offers ADD CONSTRAINT DF_offers_approval_status DEFAULT 'Pending' FOR approval_status;
    ALTER TABLE lead_management.offers ADD CONSTRAINT CK_offers_approval_status CHECK(approval_status IN('Pending','Approved','Rejected'));
    CREATE INDEX IX_offers_approval_status ON lead_management.offers(approval_status,created_at,id);
END;
GO

DECLARE @active_default sysname;
SELECT @active_default=dc.name
FROM sys.default_constraints dc
JOIN sys.columns c ON c.default_object_id=dc.object_id
WHERE dc.parent_object_id=OBJECT_ID('lead_management.offers') AND c.name='is_active';
IF @active_default IS NOT NULL AND @active_default<>'DF_offers_is_active'
    EXEC('ALTER TABLE lead_management.offers DROP CONSTRAINT ['+@active_default+']');
IF NOT EXISTS (SELECT 1 FROM sys.default_constraints WHERE name='DF_offers_is_active')
    ALTER TABLE lead_management.offers ADD CONSTRAINT DF_offers_is_active DEFAULT 0 FOR is_active;
UPDATE lead_management.offers SET is_active=0 WHERE approval_status<>'Approved';
