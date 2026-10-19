using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController,Authorize(Policy="active-session"),Route("api/notifications")]
public sealed class NotificationsController(NotificationsRepository notifications):ControllerBase
{
    [HttpGet]
    public async Task<ActionResult<NotificationsPageResponse>> Get(
        [FromQuery] int pageSize=50,[FromQuery] long? beforeId=null,CancellationToken token=default)
    {
        if(pageSize is <1 or >100)return BadRequest(new{message="Page size must be between 1 and 100."});
        if(beforeId is <=0)return BadRequest(new{message="The notification cursor is invalid."});
        return Ok(await notifications.GetPageAsync(pageSize,beforeId,token));
    }

    [HttpPost("{id:long}/read")]
    public async Task<IActionResult> MarkRead(long id,CancellationToken token)
    {
        if(id<=0)return BadRequest(new{message="The notification ID is invalid."});
        await notifications.MarkReadAsync(id,token);
        return NoContent();
    }

    [HttpPost("read-all")]
    public async Task<IActionResult> MarkAllRead(CancellationToken token)
    {
        await notifications.MarkAllReadAsync(token);
        return NoContent();
    }

    [HttpDelete]
    public async Task<IActionResult> DismissAll(CancellationToken token)
    {
        await notifications.DismissAllAsync(token);
        return NoContent();
    }
}
