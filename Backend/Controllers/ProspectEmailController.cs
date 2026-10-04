using System.Net;
using System.Security.Claims;
using System.Text.Encodings.Web;
using Backend.Contracts;
using Backend.Data;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "module:prospects")]
[Route("api/prospects")]
public sealed class ProspectEmailController(
    ProspectsRepository prospects,
    OffersRepository offers,
    ConnectedMailboxRepository mailboxes,
    MailboxInboxService mailboxService) : ControllerBase
{
    private static readonly byte[] TrackingPixel = Convert.FromBase64String("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==");

    [HttpPost("{id:long}/send-email")]
    [Authorize(Policy = "prospects.update")]
    public async Task<ActionResult<ProspectResponse>> SendEmail(long id, CancellationToken token)
    {
        if (id < 1) return BadRequest(new { message = "A valid numeric prospect ID is required." });
        var prospect = await prospects.GetByIdAsync(id, token);
        if (prospect is null) return NotFound(new { message = $"Prospect with ID {id} was not found." });
        if (prospect.Status != "Queued") return Conflict(new { message = "Only queued prospects can be emailed." });
        if (string.IsNullOrWhiteSpace(prospect.Email)) return BadRequest(new { message = "This prospect does not have an email address." });
        var recipient = prospect.Email;
        var offer = await offers.GetCurrentAsync(token);
        if (offer is null) return Conflict(new { message = "Save an active offer before sending email." });
        var mailbox = await mailboxes.GetDefaultConnectionSettingsAsync(token);
        if (mailbox is null) return Conflict(new { message = "Connect a mailbox before sending email." });

        var subject = ProspectEmailTemplate.Merge(offer.EmailSubject, prospect).Trim();
        var body = ProspectEmailTemplate.Merge(offer.EmailBody, prospect).Trim();
        var trackingToken = Guid.NewGuid();
        prospect = await prospects.PrepareEmailAsync(id, subject, body, trackingToken, token);
        if (prospect?.Status != "Queued") return Conflict(new { message = "This prospect is no longer queued." });

        var trackingUrl = Url.ActionLink(nameof(TrackEmailOpen), values: new { token = trackingToken })!;
        var htmlBody = HtmlEncoder.Default.Encode(body)
            .Replace("\r\n", "<br>", StringComparison.Ordinal)
            .Replace("\n", "<br>", StringComparison.Ordinal)
            + $"<img src=\"{WebUtility.HtmlEncode(trackingUrl)}\" width=\"1\" height=\"1\" alt=\"\" style=\"display:block;width:1px;height:1px;border:0\">";
        await mailboxService.SendAsync(mailbox, new([recipient], null, subject, body, null, htmlBody), token);

        var sent = await prospects.UpdateStatusAsync(id, "Email Sent", CurrentActor(), token);
        return sent is null
            ? Conflict(new { message = "The email was delivered, but the prospect status could not be updated." })
            : Ok(sent);
    }

    [AllowAnonymous]
    [HttpGet("email-open/{token:guid}.gif")]
    [ResponseCache(Location = ResponseCacheLocation.None, NoStore = true)]
    public async Task<IActionResult> TrackEmailOpen(Guid token, CancellationToken cancellationToken)
    {
        await prospects.MarkOpenedAsync(token, cancellationToken);
        Response.Headers.CacheControl = "no-store, no-cache, must-revalidate";
        return File(TrackingPixel, "image/gif");
    }

    private string CurrentActor() => User.FindFirstValue("name")
        ?? User.FindFirstValue("username")
        ?? User.FindFirstValue(ClaimTypes.Email)
        ?? "Authenticated user";
}
