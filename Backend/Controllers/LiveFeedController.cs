using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "module:prospects")]
[Route("api/live-feed")]
public sealed class LiveFeedController(
    LiveFeedRepository repository,
    ProspectsRepository prospectsRepository) : ControllerBase
{
    [HttpGet]
    [ProducesResponseType<LiveFeedPageResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    public async Task<ActionResult<LiveFeedPageResponse>> GetPage(
        [FromQuery] int page = 1,
        [FromQuery] int pageSize = 21,
        [FromQuery] string? status = null,
        [FromQuery] string? type = null,
        [FromQuery] string? searchField = null,
        [FromQuery] string? search = null,
        [FromQuery] DateOnly? openedFrom = null,
        [FromQuery] DateOnly? openedTo = null,
        [FromQuery] DateOnly? createdFrom = null,
        [FromQuery] DateOnly? createdTo = null,
        [FromQuery] Guid? ownerUserId = null,
        CancellationToken cancellationToken = default)
    {
        if (page < 1)
            return BadRequest(new { message = "Page must be at least 1." });
        if (pageSize is < 1 or > 100)
            return BadRequest(new { message = "Page size must be between 1 and 100." });
        if (openedFrom > openedTo)
            return BadRequest(new { message = "Open date From cannot be after To." });
        if (createdFrom > createdTo)
            return BadRequest(new { message = "Created date From cannot be after To." });

        var normalizedSearch = search?.Trim();
        var normalizedSearchField = searchField?.Trim().ToLowerInvariant() ?? "name";
        if (normalizedSearch?.Length > 200)
            return BadRequest(new { message = "Search cannot exceed 200 characters." });
        if (!string.IsNullOrEmpty(normalizedSearch)
            && normalizedSearchField is not ("id" or "name" or "zipcode"))
            return BadRequest(new { message = "Search field must be id, name, or zipcode." });

        var result = await repository.GetPageAsync(
            page,
            pageSize,
            status?.Trim(),
            type?.Trim(),
            normalizedSearchField,
            normalizedSearch,
            openedFrom,
            openedTo,
            createdFrom,
            createdTo,
            ownerUserId,
            cancellationToken);

        return Ok(new LiveFeedPageResponse(result.Items, result.TotalCount, page, pageSize));
    }

    [HttpPost("{id:long}")]
    [Authorize(Policy = "prospects.update")]
    [ProducesResponseType<LiveFeedResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    public async Task<ActionResult<LiveFeedResponse>> RecordEmailOpened(
        long id,
        CancellationToken cancellationToken)
    {
        if (id < 1)
            return BadRequest(new { message = "A valid numeric prospect ID is required." });

        var actor = User.FindFirstValue("name")
            ?? User.FindFirstValue("username")
            ?? User.FindFirstValue(ClaimTypes.Email)
            ?? "Authenticated user";
        var liveFeedRecord = await repository.RecordEmailOpenedAsync(id, actor, cancellationToken);
        if (liveFeedRecord is not null)
            await prospectsRepository.UpdateStatusAsync(id, "Email Opened", actor, cancellationToken);
        return liveFeedRecord is null
            ? NotFound(new { message = $"Prospect with ID {id} was not found." })
            : Ok(liveFeedRecord);
    }
}
