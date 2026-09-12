using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "module:prospects")]
[Route("api/internal/prospects/duplicates:lookup")]
public sealed class InternalProspectDuplicatesController(ProspectsRepository repository) : ControllerBase
{
    internal const int MaximumBatchSize = 500;
    private const string MatchedRule = "normalized_email";

    [HttpPost]
    [ProducesResponseType<ProspectDuplicateLookupResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    public async Task<ActionResult<ProspectDuplicateLookupResponse>> Lookup(
        ProspectDuplicateLookupRequest request,
        CancellationToken cancellationToken)
    {
        if (request.Emails is null || request.Emails.Count == 0)
            return BadRequest(new { message = "At least one email is required." });
        if (request.Emails.Count > MaximumBatchSize)
            return BadRequest(new { message = $"No more than {MaximumBatchSize} emails may be checked at once." });

        var normalizedEmails = new List<string>(request.Emails.Count);
        foreach (var email in request.Emails)
        {
            string? normalizedEmail;
            try
            {
                normalizedEmail = ProspectEmailNormalizer.Normalize(email);
            }
            catch (FormatException exception)
            {
                return BadRequest(new { message = exception.Message });
            }

            if (normalizedEmail is null)
                return BadRequest(new { message = "Each email must be non-empty and valid." });
            normalizedEmails.Add(normalizedEmail);
        }

        var lookup = await repository.GetNormalizedEmailMatchesAsync(
            normalizedEmails,
            cancellationToken);
        var matches = normalizedEmails
            .Select(email => new ProspectDuplicateLookupMatch(
                email,
                lookup.ExistingProspectEmails.Contains(email),
                MatchedRule,
                BuildMatchTypes(
                    lookup.ExistingProspectEmails.Contains(email),
                    lookup.SuppressedEmails.Contains(email))))
            .ToArray();

        return Ok(new ProspectDuplicateLookupResponse(matches));
    }

    private static IReadOnlyList<string> BuildMatchTypes(bool existingProspect, bool emailSuppressed)
    {
        var matches = new List<string>(2);
        if (existingProspect) matches.Add("existing_prospect");
        if (emailSuppressed) matches.Add("email_suppressed");
        return matches;
    }
}
