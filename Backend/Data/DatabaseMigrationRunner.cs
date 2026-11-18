using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class DatabaseMigrationRunner(
    SqlConnectionFactory factory,
    ILogger<DatabaseMigrationRunner> logger)
{
    private static readonly string[] CampaignMigrationFiles =
    [
        "023_campaign_automatic_stopping.sql",
        "024_campaign_delivery_safety.sql",
        "025_campaign_tracking.sql",
        "026_auth_refresh_sessions.sql",
        "027_settings_submodules.sql",
        "028_agency_branding.sql",
        "029_control_hub.sql",
        "030_repair_tenant_role_permissions.sql",
        "031_platform_audit_logs.sql",
        "029_sync_campaign_prospect_status.sql",
        "030_campaign_message_content_snapshot.sql",
        "032_multi_mailbox_campaign_foundation.sql",
        "033_campaign_mailbox_lifecycle.sql",
        "034_removed_mailbox_state.sql",
        "035_dnd_module.sql",
        "036_worker_auth_sessions.sql",
        "037_transferable_mailbox_assignments.sql",
        "038_campaigns_module.sql",
        "039_backfill_prospect_industries.sql",
        "040_canonicalize_verified_industry_aliases.sql",
        "041_campaign_step_delay_modes.sql",
        "042_campaign_bounce_parser_replay.sql",
        "043_split_workspace_modules.sql",
        "044_notifications.sql",
        "045_one_time_auth_recovery.sql",
        "046_campaign_open_request_classification.sql",
        "047_mailbox_delivery_tests.sql",
        "048_unsubscribe_feedback.sql",
        "049_mailbox_test_unsubscribe_feedback.sql",
        "050_prospect_custom_fields.sql",
        "051_remember_me_sessions.sql",
        "052_expand_platform_audit_action.sql",
        "053_clear_obsolete_campaign_credential_errors.sql",
        "054_database_inbox.sql",
        "055_website_leads.sql",
    ];

    public async Task ApplyCampaignMigrationsAsync(CancellationToken cancellationToken)
    {
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        await using (var acquire = new SqlCommand("""
            DECLARE @result int;
            EXEC @result = sys.sp_getapplock
                @Resource = N'ECUSA.CampaignMigrations',
                @LockMode = N'Exclusive',
                @LockOwner = N'Session',
                @LockTimeout = 60000;
            SELECT @result;
            """, connection))
        {
            var result = Convert.ToInt32(await acquire.ExecuteScalarAsync(cancellationToken));
            if (result < 0)
                throw new InvalidOperationException($"Could not acquire the campaign migration lock (SQL result {result}).");
        }

        try
        {
            foreach (var fileName in CampaignMigrationFiles)
            {
                var path = Path.Combine(AppContext.BaseDirectory, "Database", fileName);
                if (!File.Exists(path))
                    throw new InvalidOperationException($"Required database migration is missing from the deployment: {fileName}.");

                var sql = await File.ReadAllTextAsync(path, cancellationToken);
                await using var command = new SqlCommand(sql, connection);
                await command.ExecuteNonQueryAsync(cancellationToken);
                logger.LogInformation("Applied idempotent campaign database migration {Migration}.", fileName);
            }
        }
        finally
        {
            await using var release = new SqlCommand(
                "EXEC sys.sp_releaseapplock @Resource=N'ECUSA.CampaignMigrations', @LockOwner=N'Session';",
                connection);
            await release.ExecuteNonQueryAsync(CancellationToken.None);
        }
    }
}
