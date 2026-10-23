using System.Net.Mail;
using System.Security.Cryptography;
using System.Security.Claims;
using System.Text;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "module:campaigns")]
[Route("api/campaigns")]
public sealed class CampaignsController(
    ProspectsRepository prospects,
    CampaignsRepository campaigns,
    ConnectedMailboxRepository mailboxes,
    MailboxInboxService mailboxService,
    MailboxConnectionTester mailboxConnectionTester,
    ITenantContextAccessor tenantAccessor) : ControllerBase
{
    [HttpGet]
    public async Task<ActionResult<IReadOnlyList<CampaignSummaryResponse>>> List(
        [FromQuery] string? status,CancellationToken cancellationToken)
    {
        var normalized=status?.Trim().ToLowerInvariant();
        if(normalized is not null and not ("draft" or "scheduled" or "running" or "paused" or "completed" or "cancelled"))
            return BadRequest(new{message="Unknown campaign status."});
        return Ok(await campaigns.ListAsync(normalized,cancellationToken));
    }

    [HttpGet("metrics")]
    public async Task<ActionResult<CampaignMessageMetricsResponse>> Metrics(CancellationToken token)
    {
        var metrics=await HttpContext.RequestServices.GetRequiredService<CampaignMessageRepository>()
            .GetMetricsAsync(tenantAccessor.RequireCurrent().CompanyId,token);
        return Ok(new CampaignMessageMetricsResponse(metrics.Pending,metrics.Sent,metrics.Failed,metrics.Overdue));
    }

    [HttpGet("daily-email-usage")]
    public async Task<ActionResult<DailyEmailUsageResponse>> DailyEmailUsage(CancellationToken token) =>
        Ok(await campaigns.GetDailyEmailUsageAsync(token));

    [HttpGet("audience-options")]
    [ProducesResponseType<CampaignAudienceOptionsResponse>(StatusCodes.Status200OK)]
    public async Task<ActionResult<CampaignAudienceOptionsResponse>> GetAudienceOptions(
        CancellationToken cancellationToken) =>
        Ok(await prospects.GetCampaignAudienceOptionsAsync(cancellationToken));

    [HttpPost("import-prospects")]
    [Authorize(Policy = "prospects.create")]
    [ProducesResponseType<CampaignProspectImportResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    public async Task<ActionResult<CampaignProspectImportResponse>> ImportProspects(
        CampaignProspectImportRequest request,
        CancellationToken cancellationToken)
    {
        var tenant = tenantAccessor.RequireCurrent();
        if (!tenant.IsSuperAdmin) return Forbid();
        if (request.Rows is null || request.Rows.Count == 0)
            return BadRequest(new { message = "The workbook does not contain any lead rows." });
        if (request.Rows.Count > 2000)
            return BadRequest(new { message = "Import a maximum of 2,000 leads at a time." });

        var imported = new List<ProspectResponse>();
        var seenEmails = new HashSet<string>(StringComparer.Ordinal);
        var createdCount = 0;
        var existingCount = 0;
        var suppressedCount = 0;
        var duplicateRowCount = 0;
        var nonEmailableCount = 0;
        var actor = User.FindFirstValue("name")
            ?? User.FindFirstValue("username")
            ?? User.FindFirstValue(ClaimTypes.Email)
            ?? "SaaS Super Admin";

        for (var index = 0; index < request.Rows.Count; index++)
        {
            var row = request.Rows[index];
            if (string.IsNullOrWhiteSpace(row.Name))
                return BadRequest(new { message = $"Row {index + 2}: Name is required." });
            if (row.Name.Trim().Length > 200 || (row.Type?.Trim().Length ?? 0) > 100
                || (row.Phone?.Trim().Length ?? 0) > 30 || (row.Email?.Trim().Length ?? 0) > 320
                || (row.Website?.Trim().Length ?? 0) > 2048 || (row.Zipcode?.Trim().Length ?? 0) > 10)
                return BadRequest(new { message = $"Row {index + 2}: One or more fields exceed the allowed length." });
            if (!string.IsNullOrWhiteSpace(row.Website)
                && (!Uri.TryCreate(row.Website.Trim(), UriKind.Absolute, out var website)
                    || website.Scheme is not ("http" or "https")))
                return BadRequest(new { message = $"Row {index + 2}: Website must be a valid HTTP or HTTPS URL." });
            if (row.Latitude.HasValue != row.Longitude.HasValue || row.Latitude is < -90 or > 90 || row.Longitude is < -180 or > 180)
                return BadRequest(new { message = $"Row {index + 2}: Latitude and longitude must be supplied together and be valid." });

            var customFields=(row.CustomFields??new Dictionary<string,string>())
                .Where(field=>!string.IsNullOrWhiteSpace(field.Key)&&!string.IsNullOrWhiteSpace(field.Value))
                .ToDictionary(field=>field.Key.Trim(),field=>field.Value.Trim(),StringComparer.OrdinalIgnoreCase);
            if(customFields.Count>50||customFields.Any(field=>field.Key.Length>100||field.Value.Length>4000)
                ||Encoding.UTF8.GetByteCount(System.Text.Json.JsonSerializer.Serialize(customFields))>100_000)
                return BadRequest(new{message=$"Row {index+2}: Imported custom columns exceed the allowed size."});

            string? normalizedEmail;
            try { normalizedEmail = ProspectEmailNormalizer.Normalize(row.Email); }
            catch (FormatException) { normalizedEmail = null; }
            if (normalizedEmail is not null&&!seenEmails.Add(normalizedEmail))
            {
                duplicateRowCount++;
                continue;
            }

            var existing = normalizedEmail is null?null:await prospects.GetByNormalizedEmailAsync(normalizedEmail, cancellationToken);
            if (existing is not null)
            {
                await prospects.MergeCustomFieldsAsync(existing.Id,customFields,cancellationToken);
                imported.Add(await prospects.GetByIdAsync(existing.Id,cancellationToken)??existing);
                existingCount++;
                continue;
            }

            var status = string.IsNullOrWhiteSpace(row.Status) ? "Queued" : row.Status.Trim();
            if (status is not ("Queued" or "Email Sent" or "Email Opened"))
                return BadRequest(new { message = $"Row {index + 2}: Status must be Queued, Email Sent, or Email Opened." });
            try
            {
                var rowIdentity=normalizedEmail??System.Text.Json.JsonSerializer.Serialize(new
                {
                    name=row.Name.Trim(),type=row.Type?.Trim(),phone=row.Phone?.Trim(),address=row.Address?.Trim(),customFields
                });
                var importKeySource = $"{tenant.CompanyId:N}:{rowIdentity}";
                var importKeyHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(importKeySource)));
                var result = await prospects.CreateAsync(new CreateProspectRequest(
                    row.Name.Trim(), string.IsNullOrWhiteSpace(row.Type) ? "Imported" : row.Type.Trim(),
                    row.Phone?.Trim(), normalizedEmail, row.Address?.Trim(), row.Website?.Trim(), row.Zipcode?.Trim(),
                    status, null, row.Latitude, row.Longitude), actor, $"campaign-import:{importKeyHash}", cancellationToken);
                await prospects.MergeCustomFieldsAsync(result.Prospect.Id,customFields,cancellationToken);
                if (!string.IsNullOrWhiteSpace(row.EmailSubject) && !string.IsNullOrWhiteSpace(row.EmailBody))
                    await prospects.UpdateEmailContentAsync(result.Prospect.Id, row.EmailSubject.Trim(), row.EmailBody.Trim(), cancellationToken);
                imported.Add(await prospects.GetByIdAsync(result.Prospect.Id, cancellationToken) ?? result.Prospect);
                if(normalizedEmail is null)nonEmailableCount++;
                if (result.Created) createdCount++; else existingCount++;
            }
            catch (ProspectEmailAlreadyExistsException)
            {
                if(normalizedEmail is null)throw;
                var concurrent = await prospects.GetByNormalizedEmailAsync(normalizedEmail, cancellationToken);
                if (concurrent is not null)
                {
                    await prospects.MergeCustomFieldsAsync(concurrent.Id,customFields,cancellationToken);
                    imported.Add(await prospects.GetByIdAsync(concurrent.Id,cancellationToken)??concurrent);
                    existingCount++;
                }
            }
            catch (ProspectEmailSuppressedException) { suppressedCount++; }
        }

        return Ok(new CampaignProspectImportResponse(imported, createdCount, existingCount, suppressedCount, duplicateRowCount,nonEmailableCount));
    }

    [HttpPost("audience-preview")]
    [ProducesResponseType<CampaignAudiencePreviewResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    public async Task<ActionResult<CampaignAudiencePreviewResponse>> PreviewAudience(
        CampaignAudienceRequest request,
        CancellationToken cancellationToken)
    {
        var validation = NormalizeAudience(request);
        if (validation.Error is not null) return BadRequest(new { message = validation.Error });
        return Ok(await prospects.PreviewCampaignAudienceAsync(
            validation.Filters!, cancellationToken));
    }

    [HttpPost]
    [Authorize(Policy = "prospects.update")]
    [ProducesResponseType<CampaignDraftResponse>(StatusCodes.Status201Created)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status409Conflict)]
    public async Task<ActionResult<CampaignDraftResponse>> Create(
        CreateCampaignRequest request,
        CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.Name))
            return BadRequest(new { message = "Campaign name is required." });
        if (request.Name.Trim().Length > 200)
            return BadRequest(new { message = "Campaign name cannot exceed 200 characters." });
        if (request.MailboxIds is null || request.MailboxIds.Count == 0 || request.MailboxIds.Any(id => id == Guid.Empty))
            return BadRequest(new { message = "Choose at least one connected sending mailbox." });
        if (request.MailboxIds.Distinct().Count() != request.MailboxIds.Count)
            return BadRequest(new { message = "Each sending mailbox can only be selected once." });
        if (string.IsNullOrWhiteSpace(request.SendingTimezone)
            || request.SendingTimezone.Trim().Length > 100)
            return BadRequest(new { message = "A valid sending timezone is required." });
        try
        {
            _ = TimeZoneInfo.FindSystemTimeZoneById(request.SendingTimezone.Trim());
        }
        catch (TimeZoneNotFoundException)
        {
            return BadRequest(new { message = "The sending timezone was not recognized." });
        }
        catch (InvalidTimeZoneException)
        {
            return BadRequest(new { message = "The sending timezone is invalid." });
        }
        var scheduleError = ValidateSchedule(request.SendingDays, request.SendingStartTime, request.SendingEndTime, request.DailySendLimit, request.MinSendIntervalSeconds);
        if (scheduleError is not null) return BadRequest(new { message = scheduleError });
        var tenant=tenantAccessor.RequireCurrent();
        var dailyUsage=await campaigns.GetDailyEmailUsageAsync(cancellationToken);
        if(!tenant.IsSuperAdmin&&request.DailySendLimit>dailyUsage.DailyLimit)
            return BadRequest(new{message=$"Daily cap cannot exceed the company limit of {dailyUsage.DailyLimit}."});
        var mailboxLimit = await mailboxes.GetCombinedDailySendingLimitAsync(request.MailboxIds, cancellationToken);
        if (mailboxLimit is null)
            return Conflict(new { message = "Choose connected sending mailboxes from this company." });
        if (request.DailySendLimit > mailboxLimit)
            return BadRequest(new { message = $"Daily cap cannot exceed the selected mailbox capacity of {mailboxLimit}." });

        var validation = NormalizeAudience(request.Audience);
        if (validation.Error is not null) return BadRequest(new { message = validation.Error });
        var normalizedRequest = request with
        {
            Name = request.Name.Trim(),
            SendingTimezone = request.SendingTimezone.Trim(),
            DailySendLimit = request.DailySendLimit,
            Audience = validation.Audience!
        };
        var campaign = await campaigns.CreateDraftAsync(
            normalizedRequest, validation.Filters!, cancellationToken);
        return campaign is null
            ? Conflict(new { message = "Choose a connected mailbox from this company." })
            : StatusCode(StatusCodes.Status201Created, campaign);
    }

    [HttpGet("{id:long}")]
    [ProducesResponseType<CampaignDetailsResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    public async Task<ActionResult<CampaignDetailsResponse>> Get(
        long id, CancellationToken cancellationToken)
    {
        var campaign = await campaigns.GetAsync(id, cancellationToken);
        return campaign is null ? NotFound() : Ok(campaign);
    }

    [HttpGet("{id:long}/results")]
    public async Task<ActionResult<CampaignResultsResponse>> Results(long id,CancellationToken cancellationToken)
    {
        var result=await campaigns.GetResultsAsync(id,cancellationToken);
        return result is null?NotFound():Ok(result);
    }

    [HttpPost("{id:long}/pause")]
    [Authorize(Policy = "prospects.update")]
    public async Task<IActionResult> Pause(long id,CancellationToken token)=>
        await campaigns.ChangeStatusAsync(id,"paused",token)?NoContent():Conflict(new{message="Only running campaigns can be paused."});

    [HttpPost("{id:long}/run-now")]
    [Authorize(Policy = "prospects.update")]
    public async Task<IActionResult> RunNow(long id,CancellationToken token)=>
        await campaigns.RunNowAsync(id,token)
            ? NoContent()
            : Conflict(new{message="This campaign has no pending first email that can be sent now."});

    [HttpPost("{id:long}/resume")]
    [Authorize(Policy = "prospects.update")]
    public async Task<IActionResult> Resume(long id,CancellationToken token)
    {
        var campaign=await campaigns.GetAsync(id,token);
        if(campaign?.Status!="paused")return Conflict(new{message="Only paused campaigns can be resumed."});
        try
        {
            foreach(var mailboxId in campaign.MailboxIds)
            {
                var settings=await mailboxes.GetConnectionSettingsAsync(mailboxId,token);
                if(settings is null)return Conflict(new{message="Reconnect every selected sending mailbox before resuming."});
                await mailboxConnectionTester.TestAsync(settings,token);
            }
        }
        catch(OperationCanceledException) when(token.IsCancellationRequested)
        {
            throw;
        }
        catch(CryptographicException)
        {
            return Conflict(new{message="A selected sending mailbox still has unreadable saved credentials. Reconnect it with fresh credentials before resuming."});
        }
        catch(Exception exception) when(exception is IOException or System.Net.Sockets.SocketException or MailKit.Security.AuthenticationException or MailKit.Security.SslHandshakeException or OperationCanceledException)
        {
            return Conflict(new{message="A selected sending mailbox failed its connection test. Reconnect it before resuming."});
        }
        return await campaigns.ChangeStatusAsync(id,"running",token)
            ? NoContent()
            : Conflict(new{message="The campaign could not be resumed because its mailbox state changed. Refresh and try again."});
    }

    [HttpPost("{id:long}/stop")]
    [Authorize(Policy = "prospects.update")]
    public async Task<IActionResult> Stop(long id,CancellationToken token)=>
        await campaigns.StopAsync(id,token)?NoContent():Conflict(new{message="This campaign can no longer be stopped."});

    [HttpPost("{id:long}/duplicate")]
    [Authorize(Policy = "prospects.update")]
    public async Task<ActionResult<CampaignDraftResponse>> Duplicate(long id,CancellationToken token)
    {
        var copy=await campaigns.DuplicateAsync(id,token);
        return copy is null?NotFound():StatusCode(StatusCodes.Status201Created,copy);
    }

    [HttpPut("{id:long}")]
    [Authorize(Policy = "prospects.update")]
    public async Task<ActionResult<CampaignDetailsResponse>> Update(
        long id, UpdateCampaignRequest request, CancellationToken cancellationToken)
    {
        var error = ValidateDraft(request);
        if (error is not null) return BadRequest(new { message = error });
        var tenant=tenantAccessor.RequireCurrent();
        var dailyUsage=await campaigns.GetDailyEmailUsageAsync(cancellationToken);
        if(!tenant.IsSuperAdmin&&request.DailySendLimit>dailyUsage.DailyLimit)
            return BadRequest(new{message=$"Daily cap cannot exceed the company limit of {dailyUsage.DailyLimit}."});
        var mailboxLimit = await mailboxes.GetCombinedDailySendingLimitAsync(request.MailboxIds, cancellationToken);
        if (mailboxLimit is null)
            return Conflict(new { message = "Choose connected sending mailboxes from this company." });
        if (request.DailySendLimit > mailboxLimit)
            return BadRequest(new { message = $"Daily cap cannot exceed the selected mailbox capacity of {mailboxLimit}." });
        var audience=request.Audience is null?null:NormalizeAudience(request.Audience);
        if(audience?.Error is not null)return BadRequest(new{message=audience.Error});
        var sanitized=request with
        {
            Audience=audience?.Audience,
            Steps=request.Steps.Select(step=>step with{HtmlBody=CampaignEmailHtml.Sanitize(step.HtmlBody)}).ToArray()
        };
        CampaignDetailsResponse? updated;
        try
        {
            updated = await campaigns.UpdateAsync(
                id, sanitized, audience?.Filters, tenant.IsSuperAdmin, cancellationToken);
        }
        catch(Microsoft.Data.SqlClient.SqlException exception) when(exception.Number==51016)
        {
            return Conflict(new{message=exception.Message});
        }
        return updated is null
            ? Conflict(new { message = "Only draft, paused, completed, or stopped campaigns can be edited. Completed campaigns reopen as paused. Mailbox changes on a paused campaign require a Super Admin unless an existing mailbox is unavailable, and every newly selected mailbox must be connected." })
            : Ok(updated);
    }

    [HttpPost("{id:long}/test")]
    [Authorize(Policy = "prospects.update")]
    public async Task<IActionResult> SendTest(
        long id, TestCampaignRequest request, CancellationToken cancellationToken)
    {
        if (!MailAddress.TryCreate(request.Email?.Trim(), out var recipient))
            return BadRequest(new { message = "Enter a valid test email address." });
        if (request.StepPosition is < 1 or > 5)
            return BadRequest(new { message = "Choose an email step to test." });
        var message = await campaigns.GetTestMessageAsync(id, request.StepPosition, cancellationToken);
        if (message is null) return NotFound(new { message = "Save this email before testing it." });
        var mailbox = await mailboxes.GetConnectionSettingsAsync(message.MailboxId, cancellationToken);
        if (mailbox is null) return Conflict(new { message = "Reconnect the sending mailbox first." });
        const string sampleName = "Sample Prospect";
        var subject = ReplaceTokens(message.Subject, sampleName, mailbox.SenderName);
        var html = ProspectEmailTemplate.CleanHtml(ReplaceTokens(message.HtmlBody, sampleName, mailbox.SenderName));
        var plain = ProspectEmailTemplate.ToPlainText(html);
        await mailboxService.SendAsync(
            mailbox,
            new([recipient.Address], null, $"[Test] {subject}", plain, null, html),
            cancellationToken);
        return NoContent();
    }

    [HttpPost("{id:long}/launch")]
    [Authorize(Policy = "prospects.update")]
    [ProducesResponseType<CampaignLaunchResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    [ProducesResponseType(StatusCodes.Status409Conflict)]
    public async Task<ActionResult<CampaignLaunchResponse>> Launch(
        long id, CampaignLaunchRequest request, CancellationToken cancellationToken)
    {
        var mode = request.Mode?.Trim().ToLowerInvariant();
        if (mode is not ("now" or "scheduled"))
            return BadRequest(new { message = "Choose Run now or Schedule." });
        DateTimeOffset startsAt;
        CampaignDetailsResponse? details;
        try
        {
            details = await campaigns.GetAsync(id, cancellationToken);
            if (details is null) return NotFound(new { message = "The campaign draft was not found." });
            var mailboxLimit = await mailboxes.GetCombinedDailySendingLimitAsync(details.MailboxIds, cancellationToken);
            if (mailboxLimit is null)
                return Conflict(new { message = "Reconnect every selected sending mailbox before launching." });
            if (details.DailySendLimit > mailboxLimit)
                return Conflict(new { message = $"Lower the daily cap to {mailboxLimit} or less before launching. A selected mailbox capacity has changed." });
            foreach (var mailboxId in details.MailboxIds)
            {
                var settings = await mailboxes.GetConnectionSettingsAsync(mailboxId, cancellationToken);
                if (settings is null)
                    return Conflict(new { message = "Reconnect every selected sending mailbox before launching." });
                await mailboxConnectionTester.TestAsync(settings, cancellationToken);
            }
            startsAt = mode == "now"
                ? DateTimeOffset.UtcNow
                : ResolveScheduledStart(request, details.SendingTimezone);
            if (mode == "scheduled" && startsAt <= DateTimeOffset.UtcNow)
                return BadRequest(new { message = "Choose a scheduled start time in the future." });
            if (mode == "scheduled"
                && CampaignSchedule.NextAllowed(startsAt, details.SendingTimezone, details.SendingDays,
                    TimeOnly.Parse(details.SendingStartTime), TimeOnly.Parse(details.SendingEndTime)) > startsAt.AddSeconds(1))
                return BadRequest(new { message = "Choose a start time inside an active sending day and sending window." });
        }
        catch (ArgumentException exception) { return BadRequest(new { message = exception.Message }); }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { throw; }
        catch (Exception exception) when (exception is
            IOException or System.Net.Sockets.SocketException or MailKit.Security.AuthenticationException or
            MailKit.Security.SslHandshakeException or MailKit.ProtocolException or MailKit.CommandException or
            OperationCanceledException)
        {
            return Conflict(new { message = "A selected sending mailbox failed its connection test. Reconnect it before launching." });
        }
        catch (CryptographicException)
        {
            return Conflict(new { message = "The sending mailbox credentials cannot be decrypted on this server. Reconnect the mailbox before launching." });
        }
        if (details.Status == "paused")
        {
            var scheduled = mode == "scheduled";
            if (!await campaigns.RestartAsync(id, startsAt, scheduled, cancellationToken))
                return Conflict(new { message = "The edited campaign could not be restarted. Refresh and try again." });
            var activeRecipients = details.RecipientStatuses.LongCount(recipient => recipient.EnrollmentStatus == "active");
            return Ok(new CampaignLaunchResponse(id, scheduled ? "scheduled" : "running", activeRecipients,
                new CampaignAudienceExclusionsResponse(0, 0, 0), startsAt));
        }
        if (details.Status != "draft")
            return Conflict(new { message = "Only draft or paused campaigns can be started." });
        var result = await campaigns.LaunchAsync(id, startsAt, mode == "scheduled", cancellationToken);
        if (result.Campaign is not null) return Ok(result.Campaign);
        return result.NotFound
            ? NotFound(new { message = result.Error })
            : Conflict(new { message = result.Error });
    }

    private static DateTimeOffset ResolveScheduledStart(CampaignLaunchRequest request, string timeZoneId)
    {
        if (request.StartDate is null || request.StartTime is null)
            throw new ArgumentException("Choose both a start date and start time.");
        TimeZoneInfo zone;
        try { zone = TimeZoneInfo.FindSystemTimeZoneById(timeZoneId); }
        catch (TimeZoneNotFoundException) { throw new ArgumentException("The campaign timezone was not recognized."); }
        var local = request.StartDate.Value.ToDateTime(request.StartTime.Value, DateTimeKind.Unspecified);
        if (zone.IsInvalidTime(local))
            throw new ArgumentException("That local time does not exist because of daylight-saving time. Choose another time.");
        return new DateTimeOffset(local, zone.GetUtcOffset(local)).ToUniversalTime();
    }
    [HttpDelete("{id:long}")]
    [Authorize(Policy = "prospects.update")]
    public async Task<IActionResult> Delete(long id, CancellationToken cancellationToken) =>
        await campaigns.DeleteAsync(id, cancellationToken) ? NoContent() : NotFound();

    private static string? ValidateDraft(UpdateCampaignRequest request)
    {
        if (string.IsNullOrWhiteSpace(request.Name) || request.Name.Trim().Length > 200)
            return "Campaign name is required and cannot exceed 200 characters.";
        if (request.MailboxIds is null || request.MailboxIds.Count == 0 || request.MailboxIds.Any(id => id == Guid.Empty))
            return "Choose at least one connected sending mailbox.";
        if (request.MailboxIds.Distinct().Count() != request.MailboxIds.Count)
            return "Each sending mailbox can only be selected once.";
        if (string.IsNullOrWhiteSpace(request.SendingTimezone)
            || request.SendingTimezone.Trim().Length > 100)
            return "Choose a valid sending timezone.";
        try { _ = TimeZoneInfo.FindSystemTimeZoneById(request.SendingTimezone.Trim()); }
        catch (TimeZoneNotFoundException) { return "The sending timezone was not recognized."; }
        catch (InvalidTimeZoneException) { return "The sending timezone is invalid."; }
        var scheduleError = ValidateSchedule(request.SendingDays, request.SendingStartTime, request.SendingEndTime, request.DailySendLimit, request.MinSendIntervalSeconds);
        if (scheduleError is not null) return scheduleError;
        if (request.Steps.Count is < 1 or > CampaignLimits.MaxSteps) return "Add between one and five emails.";
        if(request.Steps.Sum(step=>(long)step.HtmlBody.Length+step.PlainTextBody.Length)>CampaignLimits.MaxTotalSequenceCharacters)
            return "The complete email sequence is too large.";
        foreach (var step in request.Steps)
        {
            if (step.DelayMinutes is < 0 or > 129600)
                return "Email delays must be between 0 and 90 days.";
            if (step.DelayMode is not ("fixed" or "random" or "fixed_time" or "random_time"))
                return "Choose a valid email delay type.";
            if (step.DelayMode == "random" && (step.DelayMaxMinutes is null || step.DelayMaxMinutes < step.DelayMinutes || step.DelayMaxMinutes > 129600))
                return "Random email delays need a valid maximum of 90 days or fewer.";
            if (step.DelayMode is "fixed_time" or "random_time")
            {
                if (!TimeOnly.TryParse(step.SendTimeStart, out var start)
                    || !TimeOnly.TryParse(step.SendTimeEnd, out var end)
                    || step.DelayMode == "fixed_time" && start != end
                    || step.DelayMode == "random_time" && end <= start)
                    return "Choose a valid follow-up sending time or time window.";
            }
            if (string.IsNullOrWhiteSpace(step.Subject) || step.Subject.Trim().Length > 500)
                return "Every email needs a subject of 500 characters or fewer.";
            if (string.IsNullOrWhiteSpace(step.HtmlBody) || string.IsNullOrWhiteSpace(step.PlainTextBody))
                return "Every email needs message content.";
            if(step.HtmlBody.Length>CampaignLimits.MaxBodyCharacters||step.PlainTextBody.Length>CampaignLimits.MaxBodyCharacters)
                return "Each email body must be 200,000 characters or fewer.";
        }
        return null;
    }

    private static string? ValidateSchedule(byte days, string start, string end, int dailyLimit, int minIntervalSeconds)
    {
        if (days is < 1 or > 127) return "Choose at least one sending day.";
        if (!TimeOnly.TryParseExact(start, "HH:mm", out var startTime)
            || !TimeOnly.TryParseExact(end, "HH:mm", out var endTime)
            || startTime >= endTime)
            return "Choose a valid sending window with a start time before the end time.";
        if (dailyLimit is < 1 or > 1000) return "Daily send limit must be between 1 and 1,000.";
        if (minIntervalSeconds is < 0 or > 86400) return "Minimum send interval must be between 0 and 24 hours.";
        return null;
    }

    private static string ReplaceTokens(string value, string name, string senderName) => value
        .Replace("{{name}}", name, StringComparison.OrdinalIgnoreCase)
        .Replace("{{company}}", "Sample Company", StringComparison.OrdinalIgnoreCase)
        .Replace("{{email}}", "prospect@example.com", StringComparison.OrdinalIgnoreCase)
        .Replace("{{senderName}}", senderName, StringComparison.OrdinalIgnoreCase)
        .Replace("{{sender}}", senderName, StringComparison.OrdinalIgnoreCase);

    private AudienceValidation NormalizeAudience(CampaignAudienceRequest? request)
    {
        if (request is null) return new(null, null, "Audience is required.");
        var type = request.AudienceType?.Trim().ToLowerInvariant();
        if (type is not ("all_eligible" or "category" or "custom"))
            return new(null, null, "Audience type must be all_eligible, category, or custom.");

        var categories = (request.Categories ?? [])
            .Append(request.Category ?? string.Empty)
            .Select(category => category.Trim())
            .Where(category => category.Length > 0)
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToArray();
        if (type == "category" && categories.Length == 0)
            return new(null, null, "Choose at least one prospect category.");
        if (categories.Any(category => category.Length > 100))
            return new(null, null, "Prospect categories cannot exceed 100 characters.");

        var source = request.Filters ?? new();
        if (source.CreatedFrom > source.CreatedTo)
            return new(null, null, "Created date From cannot be after To.");
        if (source.UpdatedFrom > source.UpdatedTo)
            return new(null, null, "Updated date From cannot be after To.");
        if (source.Search?.Trim().Length > 200)
            return new(null, null, "Search cannot exceed 200 characters.");
        var prospectIds = (source.ProspectIds ?? []).Where(id => id > 0).Distinct().ToArray();
        if (prospectIds.Length > CampaignLimits.MaxAudienceSize)
            return new(null, null, $"Choose no more than {CampaignLimits.MaxAudienceSize:N0} prospects.");

        var searchField = source.SearchField?.Trim().ToLowerInvariant() ?? "all";
        if (!string.IsNullOrWhiteSpace(source.Search)
            && searchField is not ("all" or "id" or "name" or "zipcode" or "email"))
            return new(null, null, "Search field must be all, id, name, zipcode, or email.");

        var search = source.Search?.Trim();
        if (searchField == "email" && !string.IsNullOrEmpty(search))
        {
            try
            {
                search = ProspectEmailNormalizer.Normalize(search);
            }
            catch (FormatException exception)
            {
                return new(null, null, exception.Message);
            }
        }

        var tenant = tenantAccessor.RequireCurrent();
        var filters = source with
        {
            Status = source.Status?.Trim(),
            Type = type == "category" ? null : source.Type?.Trim(),
            Types = type == "category" ? categories : null,
            SearchField = searchField,
            Search = search,
            ProspectIds = prospectIds,
            OwnerUserId = tenant.ResolveOwnerUserId(source.OwnerUserId)
        };
        return new(
            request with
            {
                AudienceType = type,
                Category = type == "category" && categories.Length == 1 ? categories[0] : null,
                Categories = type == "category" ? categories : null,
                Filters = filters
            },
            filters,
            null);
    }

    private sealed record AudienceValidation(
        CampaignAudienceRequest? Audience,
        CampaignAudienceFilters? Filters,
        string? Error);
}
