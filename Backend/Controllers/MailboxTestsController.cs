using System.Net.Mail;
using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController,Route("api/control-hub"),Authorize(Roles="super_admin"),TenantNeutral]
public sealed class MailboxTestsController(MailboxTestRepository repository):ControllerBase
{
    [HttpPost("mailboxes/{mailboxId:guid}/tests")]
    public async Task<IActionResult> Create(Guid mailboxId,CreateMailboxTestRequest request,CancellationToken token)
    {
        if(!Guid.TryParse(User.FindFirstValue(ClaimTypes.NameIdentifier),out var actor))return Unauthorized();
        var recipients=(request.Recipients??[]).Select(x=>x.Trim().ToLowerInvariant()).Where(x=>x.Length>0).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        if(recipients.Length is <1 or >25||recipients.Any(x=>x.Length>320||!MailAddress.TryCreate(x,out var parsed)||!string.Equals(parsed.Address,x,StringComparison.OrdinalIgnoreCase)))return BadRequest(new{message="Enter between 1 and 25 valid recipient addresses."});
        if(string.IsNullOrWhiteSpace(request.Subject)||request.Subject.Trim().Length>500||string.IsNullOrWhiteSpace(request.Body)||request.Body.Trim().Length>20000)return BadRequest(new{message="Enter a subject and message. The message may contain up to 20,000 characters."});
        string? trackedUrl=null;
        if(!string.IsNullOrWhiteSpace(request.TrackedUrl))
        {
            if(!Uri.TryCreate(request.TrackedUrl.Trim(),UriKind.Absolute,out var target)||target.Scheme is not("http" or "https")||request.TrackedUrl.Trim().Length>2048)return BadRequest(new{message="The tracked link must be a valid HTTP or HTTPS address."});
            trackedUrl=target.ToString();
        }
        if(request.LinkLabel?.Trim().Length>200)return BadRequest(new{message="The link label may contain up to 200 characters."});
        var id=await repository.CreateAsync(mailboxId,actor,request with{Recipients=recipients,TrackedUrl=trackedUrl},token);
        if(id is null)return NotFound(new{message="The selected mailbox is not connected."});
        return Accepted(await repository.GetAsync(id.Value,mailboxId,token));
    }

    [HttpGet("mailboxes/{mailboxId:guid}/tests")]
    public async Task<ActionResult<IReadOnlyList<MailboxTestSummaryResponse>>> List(Guid mailboxId,CancellationToken token)=>Ok(await repository.ListAsync(mailboxId,token));

    [HttpGet("mailboxes/{mailboxId:guid}/tests/{id:long}")]
    public async Task<IActionResult> Get(Guid mailboxId,long id,CancellationToken token)
    {var test=await repository.GetAsync(id,mailboxId,token);return test is null?NotFound():Ok(test);}
}
