using Backend.Data;
using Backend.Services;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController,Route("api/mailbox-test-tracking")]
public sealed class MailboxTestTrackingController(MailboxTestRepository repository):ControllerBase
{
    private static readonly byte[] Pixel=Convert.FromBase64String("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==");

    [HttpGet("open/{token:guid}")]
    public async Task<IActionResult> Open(Guid token,CancellationToken cancellationToken)
    {await RecordAsync(token,"open",cancellationToken);return File(Pixel,"image/gif");}

    [HttpGet("click/{token:guid}")]
    public async Task<IActionResult> Click(Guid token,CancellationToken cancellationToken)
    {var context=await RecordAsync(token,"click",cancellationToken);return context?.TrackedUrl is { } target?Redirect(target):NotFound();}

    [AcceptVerbs("GET","POST"),Route("unsubscribe/{token:guid}")]
    public async Task<IActionResult> Unsubscribe(Guid token,CancellationToken cancellationToken)
    {await repository.MarkUnsubscribedAsync(token,cancellationToken);return Content("This address has been unsubscribed from this mailbox test only.","text/plain");}

    private async Task<MailboxTestTrackingContext?> RecordAsync(Guid token,string eventType,CancellationToken tokenCancellation)
    {
        var ip=HttpContext.Connection.RemoteIpAddress;var ipText=ip?.ToString();var userAgent=Request.Headers.UserAgent.ToString();userAgent=userAgent[..Math.Min(500,userAgent.Length)];
        var context=await repository.TrackingContextAsync(token,ipText,tokenCancellation);if(context is null)return null;
        var requestedAt=DateTimeOffset.UtcNow;
        var decision=CampaignOpenClassifier.Classify(context.SentAt,requestedAt,ip,userAgent,context.RecentMessagesFromAddress);
        if(eventType=="open")decision=CampaignOpenClassifier.AcceptRepeatMachineOpen(decision,context.PreviousMachineOpenAt,requestedAt);
        var reason=eventType=="click"&&decision.Reason=="opened_too_quickly"?"clicked_too_quickly":decision.Reason;
        await repository.RecordTrackingAsync(context,eventType,ipText,userAgent,decision.DatabaseValue,reason,tokenCancellation);return context;
    }
}
