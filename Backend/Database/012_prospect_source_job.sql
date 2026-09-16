IF COL_LENGTH('lead_management.prospects', 'source_job_id') IS NULL
BEGIN
    ALTER TABLE lead_management.prospects
        ADD source_job_id uniqueidentifier NULL;
END;
