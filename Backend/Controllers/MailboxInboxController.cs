using System.Net.Mail;
using Backend.Contracts;
using Backend.Data;
using Backend.Services;
using MailKit.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using System.Security.Cryptography;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy="module:scraper")]
[Route("api/inbox")]
public sealed class MailboxInboxController(ConnectedMailboxRepository repository,MailboxInboxService inbox):ControllerBase
{
    [HttpGet("{mailboxId:guid}/messages")]
    public async Task<ActionResult<IReadOnlyList<MailboxMessageSummaryResponse>>> List(Guid mailboxId,[FromQuery]int limit=50,CancellationToken token=default)
    {try{var settings=await repository.GetConnectionSettingsAsync(mailboxId,token);if(settings is null)return NotFound();return Ok(await inbox.GetInboxAsync(settings,Math.Clamp(limit,1,100),token));}catch(CryptographicException){return Conflict(new{message="This mailbox connection must be reconnected by a Super Admin."});}catch(AuthenticationException){return StatusCode(StatusCodes.Status502BadGateway,new{message="The mail server rejected the saved credentials. Reconnect this mailbox."});}catch(Exception exception)when(exception is IOException or System.Net.Sockets.SocketException or SslHandshakeException){return StatusCode(StatusCodes.Status502BadGateway,new{message="The mail server could not be reached securely."});}}

    [HttpGet("{mailboxId:guid}/messages/{messageId}")]
    public async Task<ActionResult<MailboxMessageResponse>> Get(Guid mailboxId,uint messageId,CancellationToken token)
    {try{var settings=await repository.GetConnectionSettingsAsync(mailboxId,token);if(settings is null)return NotFound();var message=await inbox.GetMessageAsync(settings,messageId,token);return message is null?NotFound():Ok(message);}catch(CryptographicException){return Conflict(new{message="This mailbox connection must be reconnected by a Super Admin."});}}

    [HttpPost("{mailboxId:guid}/messages")]
    public async Task<IActionResult> Send(Guid mailboxId,SendMailboxMessageRequest request,CancellationToken token)
    {if(request.To.Count==0||request.To.Concat(request.Cc??[]).Any(x=>!MailAddress.TryCreate(x,out _)))return BadRequest(new{message="Enter at least one valid recipient."});if(string.IsNullOrWhiteSpace(request.Subject)||string.IsNullOrWhiteSpace(request.Body))return BadRequest(new{message="Subject and message are required."});try{var settings=await repository.GetConnectionSettingsAsync(mailboxId,token);if(settings is null)return NotFound();await inbox.SendAsync(settings,request,token);return NoContent();}catch(CryptographicException){return Conflict(new{message="This mailbox connection must be reconnected by a Super Admin."});}catch(AuthenticationException){return StatusCode(StatusCodes.Status502BadGateway,new{message="The mail server rejected the saved credentials. Reconnect this mailbox."});}}
}
