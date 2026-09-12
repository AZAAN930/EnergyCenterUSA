IF COL_LENGTH('app_config.scraper_configuration','google_places_base_url') IS NULL ALTER TABLE app_config.scraper_configuration ADD google_places_base_url nvarchar(1000) NULL;
IF COL_LENGTH('app_config.scraper_configuration','serper_base_url') IS NULL ALTER TABLE app_config.scraper_configuration ADD serper_base_url nvarchar(1000) NULL;
IF COL_LENGTH('app_config.scraper_configuration','ollama_base_url') IS NULL ALTER TABLE app_config.scraper_configuration ADD ollama_base_url nvarchar(1000) NULL;
IF COL_LENGTH('app_config.scraper_configuration','groq_base_url') IS NULL ALTER TABLE app_config.scraper_configuration ADD groq_base_url nvarchar(1000) NULL;
IF COL_LENGTH('app_config.scraper_configuration','gemini_base_url') IS NULL ALTER TABLE app_config.scraper_configuration ADD gemini_base_url nvarchar(1000) NULL;
