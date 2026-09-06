using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "module:offer_approvals")]
[Route("api/offer-approvals")]
public sealed class OfferApprovalsController(OffersRepository repository) : ControllerBase
{
    [HttpGet("pending")]
    public async Task<ActionResult<IReadOnlyList<OfferResponse>>> GetPending(CancellationToken token) =>
        Ok(await repository.GetPendingAsync(token));

    [HttpPost("{id:long}/review")]
    public async Task<ActionResult<OfferResponse>> Review(long id, ReviewOfferRequest request, CancellationToken token)
    {
        if (id < 1) return BadRequest(new { message = "A valid offer ID is required." });
        if (string.IsNullOrWhiteSpace(request.Reason)) return BadRequest(new { message = "A review reason is required." });
        if (request.Reason.Trim().Length > 1000) return BadRequest(new { message = "Review reason cannot exceed 1000 characters." });
        var offer = await repository.ReviewAsync(id, request.IsApproved, request.Reason, CurrentActor(), token);
        return offer is null
            ? Conflict(new { message = "This offer was already reviewed or no longer exists." })
            : Ok(offer);
    }

    private string CurrentActor() => User.FindFirstValue("name")
        ?? User.FindFirstValue("username")
        ?? User.FindFirstValue(ClaimTypes.Email)
        ?? "Compliance reviewer";
}
