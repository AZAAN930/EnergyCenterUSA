using Backend.Data;
using Backend.Services;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;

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

    [HttpGet("unsubscribe/{token:guid}")]
    [EnableRateLimiting("public-unsubscribe")]
    public IActionResult UnsubscribePage(Guid token)=>Redirect($"/?mailboxTestToken={token:D}");

    [HttpPost("unsubscribe/{token:guid}")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> Unsubscribe(Guid token,CancellationToken cancellationToken)=>
        await repository.MarkUnsubscribedAsync(token,cancellationToken)
            ? Ok(new{message="This address has been unsubscribed from this mailbox test only."})
            : NotFound(new{message="This unsubscribe link is no longer available."});

    [HttpGet("branding/{token:guid}")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> Branding(Guid token,CancellationToken cancellationToken)
    {
        var branding=await repository.GetUnsubscribeBrandingAsync(token,cancellationToken);
        return branding is null?NotFound():Ok(new{name=branding.Name,logoDataUrl=branding.LogoDataUrl,theme=branding.Theme});
    }

    [HttpPost("feedback/{token:guid}")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> Feedback(Guid token,MailboxTestFeedbackRequest request,CancellationToken cancellationToken)
    {
        var allowed=new HashSet<string>(StringComparer.Ordinal){"too_many","not_relevant","never_signed_up","not_interested","other"};
        var code=request.FeedbackCode?.Trim().ToLowerInvariant();
        if(code is null||!allowed.Contains(code))return BadRequest(new{message="Choose a feedback option."});
        var text=request.FeedbackText?.Trim();
        if(text?.Length>500)return BadRequest(new{message="Feedback must be 500 characters or fewer."});
        if(code!="other")text=null;
        return await repository.SaveUnsubscribeFeedbackAsync(token,code,text,cancellationToken)
            ? Ok(new{message="Thank you for your feedback."})
            : Conflict(new{message="Unsubscribe before sharing feedback."});
    }

    private async Task<MailboxTestTrackingContext?> RecordAsync(Guid token,string eventType,CancellationToken tokenCancellation)
    {
        var ip=HttpContext.Connection.RemoteIpAddress;var ipText=ip?.ToString();var userAgent=Request.Headers.UserAgent.ToString();userAgent=userAgent[..Math.Min(500,userAgent.Length)];
        var context=await repository.TrackingContextAsync(token,ipText,tokenCancellation);if(context is null)return null;
        var requestedAt=DateTimeOffset.UtcNow;
        var decision=CampaignOpenClassifier.Classify(context.SentAt,requestedAt,ip,userAgent,context.RecentMessagesFromAddress);
        var reason=eventType=="click"&&decision.Reason=="opened_too_quickly"?"clicked_too_quickly":decision.Reason;
        await repository.RecordTrackingAsync(context,eventType,ipText,userAgent,decision.DatabaseValue,reason,tokenCancellation);return context;
    }
}

public sealed record MailboxTestFeedbackRequest(string? FeedbackCode,string? FeedbackText);
