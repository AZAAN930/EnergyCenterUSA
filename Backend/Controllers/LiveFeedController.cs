using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize]
[Route("api/live-feed")]
public sealed class LiveFeedController(LiveFeedRepository repository) : ControllerBase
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
        CancellationToken cancellationToken = default)
    {
        if (page < 1)
            return BadRequest(new { message = "Page must be at least 1." });
        if (pageSize is < 1 or > 100)
            return BadRequest(new { message = "Page size must be between 1 and 100." });

        var result = await repository.GetPageAsync(
            page,
            pageSize,
            status?.Trim(),
            type?.Trim(),
            cancellationToken);

        return Ok(new LiveFeedPageResponse(result.Items, result.TotalCount, page, pageSize));
    }

    [HttpPost("{id:long}")]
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
        return liveFeedRecord is null
            ? NotFound(new { message = $"Prospect with ID {id} was not found." })
            : Ok(liveFeedRecord);
    }
}
