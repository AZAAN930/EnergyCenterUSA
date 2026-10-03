using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize]
[Route("api/activity-logs")]
public sealed class ActivityLogsController(ActivityLogsRepository repository) : ControllerBase
{
    private static readonly HashSet<string> AllowedSources =
        new(StringComparer.OrdinalIgnoreCase) { "Prospects", "Live Feed", "Scraper" };

    private static readonly HashSet<string> AllowedEventTypes =
        new(StringComparer.OrdinalIgnoreCase)
        {
            "prospect_created",
            "prospect_status_changed",
            "live_feed_created",
            "live_feed_updated",
            "scraper_run_started",
            "scraper_run_completed",
            "scraper_run_failed"
        };

    [HttpGet]
    [Authorize(Policy = "module:activity_logs")]
    [ProducesResponseType<ActivityLogsPageResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    public async Task<ActionResult<ActivityLogsPageResponse>> GetPage(
        [FromQuery] int page = 1,
        [FromQuery] int pageSize = 25,
        [FromQuery] string? source = null,
        [FromQuery] string? eventType = null,
        [FromQuery] string? search = null,
        [FromQuery] Guid? ownerUserId = null,
        CancellationToken cancellationToken = default)
    {
        if (page < 1) return BadRequest(new { message = "Page must be at least 1." });
        if (pageSize is < 1 or > 100)
            return BadRequest(new { message = "Page size must be between 1 and 100." });

        source = string.IsNullOrWhiteSpace(source) ? null : source.Trim();
        eventType = string.IsNullOrWhiteSpace(eventType) ? null : eventType.Trim();
        search = string.IsNullOrWhiteSpace(search) ? null : search.Trim();
        if (source is not null && !AllowedSources.Contains(source))
            return BadRequest(new { message = "Source is not valid." });
        if (eventType is not null && !AllowedEventTypes.Contains(eventType))
            return BadRequest(new { message = "Event type is not valid." });
        if (search?.Length > 200)
            return BadRequest(new { message = "Search cannot exceed 200 characters." });

        var result = await repository.GetPageAsync(
            page, pageSize, source, eventType, search, ownerUserId, cancellationToken);
        return Ok(new ActivityLogsPageResponse(result.Items, result.TotalCount, page, pageSize));
    }

    [HttpPost("scraper-run")]
    [Authorize(Policy = "lead_search.jobs.create")]
    [ProducesResponseType<ActivityLogResponse>(StatusCodes.Status201Created)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    public async Task<ActionResult<ActivityLogResponse>> RecordScraperRun(
        ScraperRunActivityRequest request,
        CancellationToken cancellationToken)
    {
        var mode = request.Mode?.Trim().ToLowerInvariant();
        var state = request.State?.Trim().ToLowerInvariant();
        if (mode is not ("single_zip" or "bulk_import" or "scheduled"))
            return BadRequest(new { message = "Scraper mode is not valid." });
        if (state is not ("started" or "completed" or "failed"))
            return BadRequest(new { message = "Scraper state is not valid." });
        if (request.ZipCount is < 0 or > 100000)
            return BadRequest(new { message = "ZIP count must be between 0 and 100,000." });
        if (mode == "single_zip" && !System.Text.RegularExpressions.Regex.IsMatch(request.ZipCode ?? "", "^\\d{5}$"))
            return BadRequest(new { message = "A five-digit ZIP code is required for a Single ZIP run." });
        if (request.ErrorMessage?.Length > 1000)
            return BadRequest(new { message = "Error message cannot exceed 1,000 characters." });

        var actor = User.FindFirstValue("name")
            ?? User.FindFirstValue("username")
            ?? User.FindFirstValue(ClaimTypes.Email)
            ?? "Authenticated user";
        var normalized = request with { Mode = mode, State = state };
        var activity = await repository.RecordScraperRunAsync(normalized, actor, cancellationToken);
        return StatusCode(StatusCodes.Status201Created, activity);
    }
}
