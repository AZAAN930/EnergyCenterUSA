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

        var liveFeedRecord = await repository.RecordEmailOpenedAsync(id, cancellationToken);
        return liveFeedRecord is null
            ? NotFound(new { message = $"Prospect with ID {id} was not found." })
            : Ok(liveFeedRecord);
    }
}
