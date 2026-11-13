using System.Net.Mail;
using System.Security.Cryptography;
using Backend.Contracts;
using Backend.Data;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy="module:inbox")]
[Route("api/inbox/stored")]
public sealed class StoredInboxController(InboxRepository inbox,ConnectedMailboxRepository mailboxes,
    InboxDeliveryService delivery,IConfiguration configuration) : ControllerBase
{
    [HttpPost("contacts")]
    [Authorize(Policy="module:prospects")]
    public async Task<ActionResult<IReadOnlyList<InboxContact>>> Contacts(IReadOnlyList<string> emails,
        [FromQuery]Guid? ownerUserId,CancellationToken token)
    {
        if(emails.Count>100||emails.Any(email=>string.IsNullOrWhiteSpace(email)||email.Length>320))return BadRequest();
        return Ok(await inbox.ContactsAsync(emails.Select(email=>email.Trim().ToLowerInvariant()).Distinct().ToArray(),ownerUserId,token));
    }

    [HttpGet("prospects/{prospectId:long}/campaigns")]
    [Authorize(Policy="module:campaigns")]
    public async Task<ActionResult<IReadOnlyList<InboxCampaignActivity>>> Campaigns(long prospectId,CancellationToken token)
        => Ok(await inbox.CampaignActivityAsync(prospectId,token));

    [HttpGet]
    public async Task<ActionResult<InboxWorkspaceResponse>> Workspace([FromQuery]Guid? mailboxId,
        [FromQuery]int limit=50,[FromQuery]DateTimeOffset? before=null,[FromQuery]long? beforeId=null,CancellationToken token=default)
    {
        if(!configuration.GetValue("Inbox:DatabaseEnabled",false))return Ok(new InboxWorkspaceResponse(false,[],[],false));
        return Ok(await inbox.WorkspaceAsync(mailboxId,Math.Clamp(limit,1,100),before,beforeId,token));
    }

    [HttpGet("{mailboxId:guid}/messages/{id:long}")]
    public async Task<ActionResult<MailboxMessageResponse>> Message(Guid mailboxId,long id,CancellationToken token)
    {
        if(!configuration.GetValue("Inbox:DatabaseEnabled",false))return NotFound();
        var message=await inbox.ConversationAsync(mailboxId,id,token);
        return message is null?NotFound():Ok(message);
    }

    [HttpPost("{mailboxId:guid}/messages")]
    public async Task<ActionResult<InboxSendResult>> Send(Guid mailboxId,StoredInboxSendRequest request,CancellationToken token)
    {
        if(!configuration.GetValue("Inbox:DatabaseEnabled",false))return NotFound();
        if(request.ClientRequestId==Guid.Empty || request.To is null || request.To.Count==0
            || request.To.Count+(request.Cc?.Count??0)>100 || request.To.Concat(request.Cc??[]).Any(x=>!MailAddress.TryCreate(x,out _)))
            return BadRequest(new { message="Enter valid recipients and a message request identifier." });
        if(string.IsNullOrWhiteSpace(request.Subject)||string.IsNullOrWhiteSpace(request.Body)
            ||request.Subject.Length>998||request.Body.Length>1_000_000)
            return BadRequest(new { message="Subject and message are required and must fit the email size limits." });
        try
        {
            var mailbox=await mailboxes.GetConnectionSettingsAsync(mailboxId,token);
            if(mailbox is null)return NotFound();
            return Ok(await delivery.SendAsync(mailbox,request,token));
        }
        catch(ArgumentException exception){return BadRequest(new { message=exception.Message });}
        catch(CryptographicException){return Conflict(new { message="This mailbox must be reconnected by a Super Admin." });}
    }
}
