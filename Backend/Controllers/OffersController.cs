using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "module:prospects")]
[Route("api/offers")]
public sealed class OffersController(OffersRepository repository) : ControllerBase
{
    [HttpGet]
    public async Task<ActionResult<IReadOnlyList<OfferResponse>>> GetAll(CancellationToken token) =>
        Ok(await repository.GetAllAsync(token));

    [HttpPost]
    [Authorize(Policy = "prospects.update")]
    public async Task<ActionResult<OfferResponse>> Create(CreateOfferRequest request, CancellationToken token)
    {
        if (string.IsNullOrWhiteSpace(request.Name)) return BadRequest(new { message = "Offer name is required." });
        if (string.IsNullOrWhiteSpace(request.EmailSubject)) return BadRequest(new { message = "Email subject is required." });
        if (string.IsNullOrWhiteSpace(request.EmailBody)) return BadRequest(new { message = "Email body is required." });
        if (request.Name.Trim().Length > 200) return BadRequest(new { message = "Offer name cannot exceed 200 characters." });
        if (request.EmailSubject.Trim().Length > 500) return BadRequest(new { message = "Email subject cannot exceed 500 characters." });
        var offer = await repository.CreateAsync(request, CurrentActor(), token);
        return StatusCode(StatusCodes.Status201Created, offer);
    }

    [HttpPatch("{id:long}/status")]
    [Authorize(Policy = "prospects.update")]
    public async Task<ActionResult<OfferResponse>> SetActive(long id, UpdateOfferStatusRequest request, CancellationToken token)
    {
        if (id < 1) return BadRequest(new { message = "A valid offer ID is required." });
        var offer = await repository.SetActiveAsync(id, request.IsActive, token);
        return offer is null ? NotFound(new { message = "Offer was not found." }) : Ok(offer);
    }

    [HttpPut("{id:long}")]
    [Authorize(Policy = "prospects.update")]
    public async Task<ActionResult<OfferResponse>> Update(long id, UpdateOfferRequest request, CancellationToken token)
    {
        if (id < 1) return BadRequest(new { message = "A valid offer ID is required." });
        var error = Validate(request.Name, request.EmailSubject, request.EmailBody);
        if (error is not null) return BadRequest(new { message = error });
        var offer = await repository.UpdateAsync(id, request, token);
        return offer is null ? NotFound(new { message = "Offer was not found." }) : Ok(offer);
    }

    [HttpDelete("{id:long}")]
    [Authorize(Policy = "offers.delete")]
    public async Task<IActionResult> Delete(long id, CancellationToken token)
    {
        if (id < 1) return BadRequest(new { message = "A valid offer ID is required." });
        return await repository.DeleteAsync(id, token)
            ? NoContent()
            : NotFound(new { message = "Offer was not found." });
    }

    private static string? Validate(string name, string subject, string body)
    {
        if (string.IsNullOrWhiteSpace(name)) return "Offer name is required.";
        if (string.IsNullOrWhiteSpace(subject)) return "Email subject is required.";
        if (string.IsNullOrWhiteSpace(body)) return "Email body is required.";
        if (name.Trim().Length > 200) return "Offer name cannot exceed 200 characters.";
        if (subject.Trim().Length > 500) return "Email subject cannot exceed 500 characters.";
        return null;
    }

    private string CurrentActor() => User.FindFirstValue("name")
        ?? User.FindFirstValue("username")
        ?? User.FindFirstValue(ClaimTypes.Email)
        ?? "Authenticated user";
}
