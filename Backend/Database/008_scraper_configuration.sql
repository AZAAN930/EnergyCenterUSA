IF OBJECT_ID('app_config.scraper_configuration', 'U') IS NULL
BEGIN
    CREATE TABLE app_config.scraper_configuration(
        id tinyint NOT NULL CONSTRAINT PK_scraper_configuration PRIMARY KEY CONSTRAINT CK_scraper_configuration_singleton CHECK(id=1),
        discovery_provider varchar(20) NOT NULL DEFAULT 'google_only',
        google_places_api_key nvarchar(1000) NULL,
        serper_api_key nvarchar(1000) NULL,
        intent_provider varchar(20) NOT NULL DEFAULT 'auto',
        primary_model nvarchar(200) NULL,
        primary_api_key nvarchar(1000) NULL,
        fallback_provider varchar(20) NULL,
        fallback_model nvarchar(200) NULL,
        fallback_api_key nvarchar(1000) NULL,
        updated_at datetimeoffset NOT NULL DEFAULT SYSUTCDATETIME(),
        updated_by uniqueidentifier NULL REFERENCES auth.users(id)
    );
    INSERT app_config.scraper_configuration(id) VALUES(1);
END;
