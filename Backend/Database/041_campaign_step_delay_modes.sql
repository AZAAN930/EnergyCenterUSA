IF COL_LENGTH('lead_management.campaign_steps', 'delay_mode') IS NULL
    ALTER TABLE lead_management.campaign_steps ADD delay_mode varchar(20) NOT NULL
        CONSTRAINT DF_campaign_steps_delay_mode DEFAULT 'fixed';
IF COL_LENGTH('lead_management.campaign_steps', 'delay_max_minutes') IS NULL
    ALTER TABLE lead_management.campaign_steps ADD delay_max_minutes int NULL;
IF COL_LENGTH('lead_management.campaign_steps', 'send_time_start') IS NULL
    ALTER TABLE lead_management.campaign_steps ADD send_time_start time(0) NULL;
IF COL_LENGTH('lead_management.campaign_steps', 'send_time_end') IS NULL
    ALTER TABLE lead_management.campaign_steps ADD send_time_end time(0) NULL;

IF NOT EXISTS(SELECT 1 FROM sys.check_constraints WHERE name='CK_campaign_steps_delay_mode')
    EXEC(N'ALTER TABLE lead_management.campaign_steps ADD
        CONSTRAINT CK_campaign_steps_delay_mode
            CHECK(delay_mode IN (''fixed'',''random'',''fixed_time'',''random_time''));');
IF NOT EXISTS(SELECT 1 FROM sys.check_constraints WHERE name='CK_campaign_steps_delay_max')
    EXEC(N'ALTER TABLE lead_management.campaign_steps ADD
        CONSTRAINT CK_campaign_steps_delay_max
            CHECK(delay_max_minutes IS NULL OR delay_max_minutes BETWEEN delay_minutes AND 129600);');
IF NOT EXISTS(SELECT 1 FROM sys.check_constraints WHERE name='CK_campaign_steps_delay_times')
    EXEC(N'ALTER TABLE lead_management.campaign_steps ADD
        CONSTRAINT CK_campaign_steps_delay_times
            CHECK(
                (delay_mode IN (''fixed'',''random'') AND send_time_start IS NULL AND send_time_end IS NULL)
                OR (delay_mode=''fixed_time'' AND send_time_start IS NOT NULL AND send_time_end=send_time_start)
                OR (delay_mode=''random_time'' AND send_time_start IS NOT NULL AND send_time_end IS NOT NULL AND send_time_end>send_time_start)
            );');
