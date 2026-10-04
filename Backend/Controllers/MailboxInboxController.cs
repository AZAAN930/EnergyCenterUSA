using System.Net.Mail;
using Backend.Contracts;
using Backend.Data;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy="module:scraper")]
[Route("api/inbox")]
public sealed class MailboxInboxController(ConnectedMailboxRepository repository,MailboxInboxService inbox):ControllerBase
{
    [HttpGet("{mailboxId:guid}/messages")]
    public async Task<ActionResult<IReadOnlyList<MailboxMessageSummaryResponse>>> List(Guid mailboxId,[FromQuery]int limit=50,CancellationToken token=default)
    {var settings=await repository.GetConnectionSettingsAsync(mailboxId,token);if(settings is null)return NotFound();return Ok(await inbox.GetInboxAsync(settings,Math.Clamp(limit,1,100),token));}

    [HttpGet("{mailboxId:guid}/messages/{messageId}")]
    public async Task<ActionResult<MailboxMessageResponse>> Get(Guid mailboxId,uint messageId,CancellationToken token)
    {var settings=await repository.GetConnectionSettingsAsync(mailboxId,token);if(settings is null)return NotFound();var message=await inbox.GetMessageAsync(settings,messageId,token);return message is null?NotFound():Ok(message);}

    [HttpPost("{mailboxId:guid}/messages")]
    public async Task<IActionResult> Send(Guid mailboxId,SendMailboxMessageRequest request,CancellationToken token)
    {if(request.To.Count==0||request.To.Concat(request.Cc??[]).Any(x=>!MailAddress.TryCreate(x,out _)))return BadRequest(new{message="Enter at least one valid recipient."});if(string.IsNullOrWhiteSpace(request.Subject)||string.IsNullOrWhiteSpace(request.Body))return BadRequest(new{message="Subject and message are required."});var settings=await repository.GetConnectionSettingsAsync(mailboxId,token);if(settings is null)return NotFound();await inbox.SendAsync(settings,request,token);return NoContent();}
}
