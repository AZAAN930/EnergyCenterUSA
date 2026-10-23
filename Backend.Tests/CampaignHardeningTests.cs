using Backend.Contracts;
using Backend.Controllers;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Tests;

public sealed class CampaignHardeningTests
{
    [Fact]
    public void Html_sanitizer_keeps_basic_formatting_and_neutralizes_active_content()
    {
        var result=CampaignEmailHtml.Sanitize("<p onclick=\"steal()\">Hello <strong>there</strong><script>alert(1)</script><img src=x onerror=steal()></p>");

        Assert.Contains("<p>Hello <strong>there</strong>",result);
        Assert.DoesNotContain("<script>",result,StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("<img",result,StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("<p onclick",result,StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Html_sanitizer_preserves_editor_line_breaks()
    {
        Assert.Equal("Hi {{name}},<br><br>Best,<br>{{senderName}}",CampaignEmailHtml.Sanitize("Hi {{name}},\n\nBest,\n{{senderName}}"));
    }

    [Fact]
    public void Html_sanitizer_keeps_safe_links_and_rejects_active_urls()
    {
        var safe=CampaignEmailHtml.Sanitize("Book <a href=\"https://example.test/call?from=email&slot=1\">a call</a>.");
        var unsafeLink=CampaignEmailHtml.Sanitize("Click <a href=\"javascript:alert(1)\">this</a>.");

        Assert.Contains("<a href=\"https://example.test/call?from=email&amp;slot=1\" target=\"_blank\" rel=\"noopener noreferrer\">a call</a>",safe);
        Assert.DoesNotContain("javascript:",unsafeLink,StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Sending_window_returns_due_time_when_already_allowed()
    {
        var due=new DateTimeOffset(2026,10,5,14,0,0,TimeSpan.Zero); // Monday

        Assert.Equal(due,CampaignSchedule.NextAllowed(due,"UTC",0b0000001,new(9,0),new(17,0)));
    }

    [Theory]
    [InlineData(7,0,9,0)]
    [InlineData(18,0,9,0)]
    public void Sending_window_moves_outside_times_to_the_next_opening(int hour,int minute,int expectedHour,int expectedMinute)
    {
        var due=new DateTimeOffset(2026,10,5,hour,minute,0,TimeSpan.Zero); // Monday
        var result=CampaignSchedule.NextAllowed(due,"UTC",0b0011111,new(9,0),new(17,0));

        var expectedDay=hour<9?5:6;
        Assert.Equal(new DateTimeOffset(2026,10,expectedDay,expectedHour,expectedMinute,0,TimeSpan.Zero),result);
    }

    [Fact]
    public void Sending_window_skips_weekends()
    {
        var fridayAfterClose=new DateTimeOffset(2026,10,9,18,0,0,TimeSpan.Zero);

        Assert.Equal(
            new DateTimeOffset(2026,10,12,9,0,0,TimeSpan.Zero),
            CampaignSchedule.NextAllowed(fridayAfterClose,"UTC",0b0011111,new(9,0),new(17,0)));
    }

    [Fact]
    public void Daily_limit_moves_next_send_to_the_next_sending_day_opening()
    {
        var wednesday=new DateTimeOffset(2026,10,21,14,52,0,TimeSpan.Zero);

        Assert.Equal(
            new DateTimeOffset(2026,10,22,13,0,0,TimeSpan.Zero),
            CampaignSchedule.NextOpeningAfter(wednesday,"America/New_York",0b0011111,new(9,0),new(17,0)));
    }

    [Fact]
    public void Fixed_step_delay_is_measured_from_the_previous_send()
    {
        var sent=new DateTimeOffset(2026,10,5,8,30,0,TimeSpan.Zero);

        Assert.Equal(sent.AddHours(2),CampaignStepSchedule.Next(sent,"UTC","fixed",120,null,null,null));
    }

    [Fact]
    public void Random_step_delay_stays_inside_the_saved_range()
    {
        var sent=new DateTimeOffset(2026,10,5,8,30,0,TimeSpan.Zero);
        var result=CampaignStepSchedule.Next(sent,"UTC","random",120,240,null,null,new Random(7));

        Assert.InRange(result,sent.AddMinutes(120),sent.AddMinutes(240));
    }

    [Fact]
    public void Fixed_send_time_uses_the_campaign_timezone()
    {
        var sent=new DateTimeOffset(2026,10,5,8,30,0,TimeSpan.Zero);

        Assert.Equal(
            new DateTimeOffset(2026,10,7,10,0,0,TimeSpan.Zero),
            CampaignStepSchedule.Next(sent,"UTC","fixed_time",2880,null,new(10,0),new(10,0)));
    }

    [Fact]
    public void Random_send_time_stays_inside_the_saved_window()
    {
        var sent=new DateTimeOffset(2026,10,5,8,30,0,TimeSpan.Zero);
        var result=CampaignStepSchedule.Next(sent,"UTC","random_time",1440,null,new(9,0),new(11,0),new Random(7));

        Assert.InRange(result,new DateTimeOffset(2026,10,6,9,0,0,TimeSpan.Zero),new DateTimeOffset(2026,10,6,11,0,0,TimeSpan.Zero));
    }

    [Fact]
    public void Campaign_limits_are_intentionally_bounded()
    {
        Assert.Equal(10_000,CampaignLimits.MaxAudienceSize);
        Assert.Equal(5,CampaignLimits.MaxSteps);
        Assert.Equal(3,CampaignLimits.MaxDeliveryAttempts);
    }

    [Fact]
    public void Campaign_launch_live_tests_every_selected_mailbox()
    {
        var source=ReadRepositoryFile("Backend", "Controllers", "CampaignsController.cs");
        var start=source.IndexOf("public async Task<ActionResult<CampaignLaunchResponse>> Launch",StringComparison.Ordinal);
        var end=source.IndexOf("private static",start,StringComparison.Ordinal);
        var launch=source[start..end];

        Assert.Contains("foreach (var mailboxId in details.MailboxIds)",launch,StringComparison.Ordinal);
        Assert.Contains("await mailboxConnectionTester.TestAsync(settings, cancellationToken)",launch,StringComparison.Ordinal);
        Assert.Contains("failed its connection test",launch,StringComparison.Ordinal);
    }

    [Fact]
    public void Custom_campaign_audience_uses_the_campaign_safety_limit_not_the_daily_send_limit()
    {
        var source=ReadRepositoryFile("Backend", "Controllers", "CampaignsController.cs");

        Assert.Contains("prospectIds.Length > CampaignLimits.MaxAudienceSize",source,StringComparison.Ordinal);
        Assert.DoesNotContain("prospectIds.Length > 1000",source,StringComparison.Ordinal);
    }

    [Fact]
    public void Prospect_custom_fields_migration_is_deployed()
    {
        var runner=ReadRepositoryFile("Backend", "Data", "DatabaseMigrationRunner.cs");
        var project=ReadRepositoryFile("Backend", "Backend.csproj");
        var migration=ReadRepositoryFile("Backend", "Database", "050_prospect_custom_fields.sql");

        Assert.Contains("050_prospect_custom_fields.sql",runner,StringComparison.Ordinal);
        Assert.Contains("050_prospect_custom_fields.sql",project,StringComparison.Ordinal);
        Assert.Contains("custom_fields nvarchar(max)",migration,StringComparison.Ordinal);
        Assert.Contains("ISJSON(custom_fields)=1",migration,StringComparison.Ordinal);
    }

    [Theory]
    [InlineData(nameof(CampaignsController.Create))]
    [InlineData(nameof(CampaignsController.Update))]
    [InlineData(nameof(CampaignsController.Launch))]
    [InlineData(nameof(CampaignsController.Pause))]
    [InlineData(nameof(CampaignsController.Resume))]
    [InlineData(nameof(CampaignsController.Stop))]
    [InlineData(nameof(CampaignsController.Duplicate))]
    [InlineData(nameof(CampaignsController.Delete))]
    public void Campaign_mutations_require_update_permission(string action)
    {
        var attribute=Assert.Single(typeof(CampaignsController).GetMethod(action)!
            .GetCustomAttributes(typeof(AuthorizeAttribute),true).Cast<AuthorizeAttribute>());

        Assert.Equal("prospects.update",attribute.Policy);
    }

    [Fact]
    public void Campaign_reads_require_campaign_module_access()
    {
        var attribute=Assert.Single(typeof(CampaignsController)
            .GetCustomAttributes(typeof(AuthorizeAttribute),true).Cast<AuthorizeAttribute>());

        Assert.Equal("module:campaigns",attribute.Policy);
    }

    [Fact]
    public void Campaign_duplication_is_company_scoped_and_manager_aware()
    {
        var source=ReadRepositoryFile("Backend", "Data", "CampaignsRepository.cs");
        var start=source.IndexOf("DuplicateAsync",StringComparison.Ordinal);
        var end=source.IndexOf("CreateDraftAsync",start,StringComparison.Ordinal);
        var duplicate=source[start..end];

        Assert.Contains("source.company_id=@companyId",duplicate,StringComparison.Ordinal);
        Assert.Contains("@ownerUserId IS NULL OR source.owner_user_id=@ownerUserId",duplicate,StringComparison.Ordinal);
        Assert.Contains("tenant.OwnerUserIdFilter",duplicate,StringComparison.Ordinal);
        Assert.DoesNotContain("mailbox.status='connected'",duplicate,StringComparison.Ordinal);
    }

    [Fact]
    public void Test_email_can_use_a_saved_step_regardless_of_campaign_status()
    {
        var source=ReadRepositoryFile("Backend", "Data", "CampaignsRepository.cs");
        var start=source.IndexOf("GetTestMessageAsync",StringComparison.Ordinal);
        var end=source.IndexOf("LaunchAsync",start,StringComparison.Ordinal);
        var testMessageQuery=source[start..end];

        Assert.Contains("@ownerUserId IS NULL OR campaign.owner_user_id=@ownerUserId",testMessageQuery,StringComparison.Ordinal);
        Assert.Contains("tenant.OwnerUserIdFilter",testMessageQuery,StringComparison.Ordinal);
        Assert.Contains("step.position=@position",testMessageQuery,StringComparison.Ordinal);
        Assert.DoesNotContain("campaign.status='draft'",testMessageQuery,StringComparison.Ordinal);
    }

    [Fact]
    public void Campaign_module_policy_is_registered()
    {
        var source=ReadRepositoryFile("Backend", "Program.cs");

        Assert.Contains("[\"campaigns\"] = \"prospects.read\"",source,StringComparison.Ordinal);
    }

    [Fact]
    public void Credential_read_failure_retries_one_message_without_pausing_the_campaign()
    {
        var source=ReadRepositoryFile("Backend", "Services", "CampaignEmailWorker.cs");
        var credentialLookup=source.IndexOf("GetConnectionSettingsAsync",StringComparison.Ordinal);
        var credentialCatch=source.IndexOf("catch(CryptographicException",credentialLookup,StringComparison.Ordinal);
        var credentialEnd=source.IndexOf("\n        }\n\n        if(mailbox",credentialCatch,StringComparison.Ordinal);
        var deliveryTry=source.IndexOf("\n        try\n",credentialCatch,StringComparison.Ordinal);

        Assert.True(credentialLookup>=0&&credentialCatch>credentialLookup&&credentialEnd>credentialCatch&&deliveryTry>credentialEnd);
        Assert.Contains("RetryOrFailAsync",source[credentialCatch..credentialEnd],StringComparison.Ordinal);
        Assert.DoesNotContain("PauseForDeliveryErrorAsync",source[credentialCatch..credentialEnd],StringComparison.Ordinal);
        Assert.DoesNotContain("catch(CryptographicException",source[deliveryTry..],StringComparison.Ordinal);
        Assert.Contains("logger.LogWarning(exception",source[deliveryTry..],StringComparison.Ordinal);
    }

    [Fact]
    public void Mailbox_authentication_failure_retries_one_message_without_pausing_the_campaign()
    {
        var source=ReadRepositoryFile("Backend", "Services", "CampaignEmailWorker.cs");
        var start=source.IndexOf("catch(AuthenticationException",StringComparison.Ordinal);
        var end=source.IndexOf("catch(Exception exception)",start,StringComparison.Ordinal);

        Assert.True(start>=0&&end>start);
        Assert.Contains("RetryOrFailAsync",source[start..end],StringComparison.Ordinal);
        Assert.DoesNotContain("PauseForDeliveryErrorAsync",source[start..end],StringComparison.Ordinal);
    }

    [Fact]
    public void Delivery_worker_never_pauses_a_campaign_for_a_mailbox_failure()
    {
        var worker=ReadRepositoryFile("Backend", "Services", "CampaignEmailWorker.cs");
        var repository=ReadRepositoryFile("Backend", "Data", "CampaignMessageRepository.cs");

        Assert.DoesNotContain("PauseForDeliveryErrorAsync",worker,StringComparison.Ordinal);
        Assert.DoesNotContain("PauseForDeliveryErrorAsync",repository,StringComparison.Ordinal);
        Assert.DoesNotContain("SET status='paused'",repository,StringComparison.Ordinal);
    }

    [Fact]
    public void Resume_clears_only_the_obsolete_credential_pause_reason()
    {
        var source=ReadRepositoryFile("Backend", "Data", "CampaignsRepository.cs");
        var changeStatus=source[source.IndexOf("ChangeStatusAsync",StringComparison.Ordinal)..source.IndexOf("RunNowAsync",StringComparison.Ordinal)];

        Assert.Contains("error_message='Sending mailbox credentials could not be decrypted. Reconnect the mailbox before resuming.'",changeStatus,StringComparison.Ordinal);
        Assert.Contains("SET error_message=NULL",changeStatus,StringComparison.Ordinal);
        Assert.Contains("SET @campaignChanged=@@ROWCOUNT",changeStatus,StringComparison.Ordinal);
        Assert.Contains("SELECT @campaignChanged",changeStatus,StringComparison.Ordinal);
        Assert.Contains("ExecuteScalarAsync",changeStatus,StringComparison.Ordinal);
        Assert.DoesNotContain("ExecuteNonQueryAsync",changeStatus,StringComparison.Ordinal);
    }

    [Theory]
    [InlineData("ConnectedMailboxRepository.cs")]
    [InlineData("ControlHubRepository.cs")]
    public void Reconnecting_a_mailbox_clears_its_obsolete_campaign_credential_error(string repository)
    {
        var source=ReadRepositoryFile("Backend", "Data", repository);

        Assert.Contains("enrollment.mailbox_id=",source,StringComparison.Ordinal);
        Assert.Contains("message.status='pending'",source,StringComparison.Ordinal);
        Assert.Contains("message.error_message='Sending mailbox credentials could not be decrypted. Reconnect the mailbox before resuming.'",source,StringComparison.Ordinal);
    }

    [Fact]
    public void Pause_reason_ignores_historical_failed_and_cancelled_message_errors()
    {
        var source=ReadRepositoryFile("Backend", "Data", "CampaignsRepository.cs");
        var start=source.IndexOf("(SELECT TOP(1) message.error_message",StringComparison.Ordinal);
        var end=source.IndexOf("FROM lead_management.campaigns campaign",start,StringComparison.Ordinal);

        Assert.True(start>=0&&end>start);
        Assert.Contains("message.status='pending'",source[start..end],StringComparison.Ordinal);
        Assert.Contains("CASE WHEN campaign.status='paused'",source[..start],StringComparison.Ordinal);
        Assert.Contains("message.error_message<>'Sending mailbox credentials could not be decrypted.",source[start..end],StringComparison.Ordinal);
    }

    [Fact]
    public void Obsolete_credential_pause_errors_are_cleared_by_deployment()
    {
        var migration=ReadRepositoryFile("Backend", "Database", "053_clear_obsolete_campaign_credential_errors.sql");
        var runner=ReadRepositoryFile("Backend", "Data", "DatabaseMigrationRunner.cs");
        var project=ReadRepositoryFile("Backend", "Backend.csproj");

        Assert.Contains("UPDATE lead_management.campaign_messages",migration,StringComparison.Ordinal);
        Assert.Contains("SET error_message=NULL",migration,StringComparison.Ordinal);
        Assert.Contains("053_clear_obsolete_campaign_credential_errors.sql",runner,StringComparison.Ordinal);
        Assert.Contains("053_clear_obsolete_campaign_credential_errors.sql",project,StringComparison.Ordinal);
    }

    [Fact]
    public void Run_now_releases_all_untouched_first_messages_without_resetting_retries()
    {
        var source=ReadRepositoryFile("Backend", "Data", "CampaignsRepository.cs");
        var runNow=source[source.IndexOf("RunNowAsync",StringComparison.Ordinal)..source.IndexOf("RestartAsync",StringComparison.Ordinal)];

        Assert.Contains("UPDATE message",runNow,StringComparison.Ordinal);
        Assert.Contains("step.position=1",runNow,StringComparison.Ordinal);
        Assert.Contains("message.attempt_count=0",runNow,StringComparison.Ordinal);
        Assert.DoesNotContain("SELECT TOP (1)",runNow,StringComparison.Ordinal);
        Assert.DoesNotContain("SET scheduled_at=@now,attempt_count=0",runNow,StringComparison.Ordinal);
    }

    [Fact]
    public void Platform_audit_action_accepts_generated_action_descriptions()
    {
        var migration=ReadRepositoryFile("Backend", "Database", "052_expand_platform_audit_action.sql");
        var runner=ReadRepositoryFile("Backend", "Data", "DatabaseMigrationRunner.cs");
        var project=ReadRepositoryFile("Backend", "Backend.csproj");

        Assert.Contains("ALTER COLUMN action varchar(64) NOT NULL",migration,StringComparison.Ordinal);
        Assert.Contains("052_expand_platform_audit_action.sql",runner,StringComparison.Ordinal);
        Assert.Contains("052_expand_platform_audit_action.sql",project,StringComparison.Ordinal);
    }

    private static string ReadRepositoryFile(params string[] path)
    {
        var directory=new DirectoryInfo(AppContext.BaseDirectory);
        while(directory is not null && !File.Exists(Path.Combine(directory.FullName,"Backend.sln"))
              && !Directory.Exists(Path.Combine(directory.FullName,".git")))
            directory=directory.Parent;
        Assert.NotNull(directory);
        return File.ReadAllText(Path.Combine([directory!.FullName,.. path]));
    }}
