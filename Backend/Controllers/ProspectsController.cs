using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize]
[Route("api/prospects")]
public sealed class ProspectsController(ProspectsRepository repository,CampaignMessageRepository? campaigns=null,Backend.Security.ITenantContextAccessor? tenantAccessor=null) : ControllerBase
{
    [HttpPost]
    [Authorize(Policy = "module:prospects")]
    [Authorize(Policy = "prospects.create")]
    [ProducesResponseType<ProspectResponse>(StatusCodes.Status201Created)]
    [ProducesResponseType<ProspectResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status409Conflict)]
    public async Task<ActionResult<ProspectResponse>> Create(
        CreateProspectRequest request,
        CancellationToken cancellationToken)
    {
        string? idempotencyKey = null;
        if (Request.Headers.TryGetValue("Idempotency-Key", out var idempotencyKeyValues))
        {
            if (idempotencyKeyValues.Count != 1 || string.IsNullOrWhiteSpace(idempotencyKeyValues[0]))
                return BadRequest(new { message = "Idempotency-Key must contain one non-empty value." });

            idempotencyKey = idempotencyKeyValues[0]!.Trim();
            if (idempotencyKey.Length > 128)
                return BadRequest(new { message = "Idempotency-Key cannot exceed 128 characters." });
        }

        if (string.IsNullOrWhiteSpace(request.Name))
            return BadRequest(new { message = "Name is required." });
        if (string.IsNullOrWhiteSpace(request.Type))
            return BadRequest(new { message = "Type is required." });
        if (request.Name.Trim().Length > 200)
            return BadRequest(new { message = "Name cannot exceed 200 characters." });
        if (request.Type.Trim().Length > 100)
            return BadRequest(new { message = "Type cannot exceed 100 characters." });
        if (request.Phone?.Trim().Length > 30)
            return BadRequest(new { message = "Phone cannot exceed 30 characters." });
        if (request.Email?.Trim().Length > 320)
            return BadRequest(new { message = "Email cannot exceed 320 characters." });
        if (request.Website?.Trim().Length > 2048)
            return BadRequest(new { message = "Website cannot exceed 2048 characters." });
        if (!string.IsNullOrWhiteSpace(request.Website)
            && (!Uri.TryCreate(request.Website.Trim(), UriKind.Absolute, out var website)
                || website.Scheme is not ("http" or "https")))
            return BadRequest(new { message = "Website must be a valid HTTP or HTTPS URL." });
        if (request.Zipcode?.Trim().Length > 10)
            return BadRequest(new { message = "Zipcode cannot exceed 10 characters." });
        if (request.Status is not null && string.IsNullOrWhiteSpace(request.Status))
            return BadRequest(new { message = "Status cannot be empty when supplied." });
        if (request.Latitude.HasValue != request.Longitude.HasValue)
            return BadRequest(new { message = "Latitude and longitude must be supplied together." });
        if (request.Latitude is < -90 or > 90)
            return BadRequest(new { message = "Latitude must be between -90 and 90." });
        if (request.Longitude is < -180 or > 180)
            return BadRequest(new { message = "Longitude must be between -180 and 180." });

        string? normalizedEmail;
        try
        {
            normalizedEmail = ProspectEmailNormalizer.Normalize(request.Email);
        }
        catch (FormatException exception)
        {
            return BadRequest(new { message = exception.Message });
        }

        var normalizedRequest = request with
        {
            Name = request.Name.Trim(),
            Type = request.Type.Trim(),
            Email = normalizedEmail,
            Website = request.Website?.Trim(),
            Status = request.Status?.Trim()
        };
        try
        {
            var result = await repository.CreateAsync(
                normalizedRequest,
                CurrentActor(),
                idempotencyKey,
                cancellationToken);
            return result.Created
                ? StatusCode(StatusCodes.Status201Created, result.Prospect)
                : Ok(result.Prospect);
        }
        catch (ProspectEmailAlreadyExistsException exception)
        {
            return Conflict(new
            {
                code = "prospect_email_already_exists",
                message = "A prospect with this email already exists.",
                normalizedEmail = exception.NormalizedEmail
            });
        }
        catch (ProspectEmailSuppressedException exception)
        {
            return Conflict(new
            {
                code = "email_suppressed",
                message = "This email address cannot be added because it is suppressed.",
                normalizedEmail = exception.NormalizedEmail
            });
        }
    }

    [HttpGet("overview")]
    [Authorize(Policy = "module:overview")]
    [ProducesResponseType<ProspectOverviewResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    public async Task<ActionResult<ProspectOverviewResponse>> GetOverview(
        [FromQuery] DateOnly? createdFrom = null,
        [FromQuery] DateOnly? createdTo = null,
        [FromQuery] int timezoneOffsetMinutes = 0,
        [FromQuery] Guid? ownerUserId = null,
        CancellationToken cancellationToken = default)
    {
        if (createdFrom > createdTo)
            return BadRequest(new { message = "Created date From cannot be after To." });
        if (timezoneOffsetMinutes is < -840 or > 840)
            return BadRequest(new { message = "Timezone offset must be between -840 and 840 minutes." });

        return Ok(await repository.GetOverviewAsync(
            createdFrom, createdTo, timezoneOffsetMinutes, ownerUserId, cancellationToken));
    }

    [HttpGet]
    [Authorize(Policy = "module:prospects")]
    [ProducesResponseType<ProspectsPageResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    public async Task<ActionResult<ProspectsPageResponse>> GetPage(
        [FromQuery] int page = 1,
        [FromQuery] int pageSize = 21,
        [FromQuery] string? status = null,
        [FromQuery] string? type = null,
        [FromQuery] string? searchField = null,
        [FromQuery] string? search = null,
        [FromQuery] DateOnly? createdFrom = null,
        [FromQuery] DateOnly? createdTo = null,
        [FromQuery] DateOnly? updatedFrom = null,
        [FromQuery] DateOnly? updatedTo = null,
        [FromQuery] string? kpi = null,
        [FromQuery] Guid? ownerUserId = null,
        CancellationToken cancellationToken = default)
    {
        if (page < 1) return BadRequest(new { message = "Page must be at least 1." });
        if (pageSize is < 1 or > 1000)
            return BadRequest(new { message = "Page size must be between 1 and 1000." });
        if (createdFrom > createdTo)
            return BadRequest(new { message = "Created date From cannot be after To." });
        if (updatedFrom > updatedTo)
            return BadRequest(new { message = "Updated date From cannot be after To." });
        if (!string.IsNullOrWhiteSpace(kpi) && kpi is not ("queued" or "sent" or "opened" or "replied"))
            return BadRequest(new { message = "Unknown prospect KPI filter." });

        var normalizedSearch = search?.Trim();
        var normalizedSearchField = searchField?.Trim().ToLowerInvariant() ?? "name";
        if (normalizedSearchField == "email" && !string.IsNullOrEmpty(normalizedSearch))
        {
            try
            {
                normalizedSearch = ProspectEmailNormalizer.Normalize(normalizedSearch);
            }
            catch (FormatException exception)
            {
                return BadRequest(new { message = exception.Message });
            }
        }
        else if (normalizedSearch?.Length > 200)
        {
            return BadRequest(new { message = "Search cannot exceed 200 characters." });
        }
        if (!string.IsNullOrEmpty(normalizedSearch)
            && normalizedSearchField is not ("all" or "id" or "name" or "zipcode" or "email"))
            return BadRequest(new { message = "Search field must be all, id, name, zipcode, or email." });

        var result = await repository.GetPageAsync(
            page, pageSize, status, type,
            normalizedSearchField, normalizedSearch,
            createdFrom, createdTo, updatedFrom, updatedTo, kpi,
            ownerUserId,
            cancellationToken);
        var isSuperAdmin=tenantAccessor?.RequireCurrent().IsSuperAdmin==true;
        var items=isSuperAdmin?result.Items:result.Items.Select(item=>item with{CustomFields=null}).ToArray();
        return Ok(new ProspectsPageResponse(items, result.TotalCount, result.AvailableTotalCount, page, pageSize,
            result.FollowUpNeededCount, result.NoResponseCount, result.EngagedOpenedCount, result.RepliesToHandleCount,
            isSuperAdmin?result.CustomFieldColumns:[]));
    }

    [HttpGet("map")]
    [Authorize(Policy = "module:prospects")]
    [ProducesResponseType<ProspectMapResponse>(StatusCodes.Status200OK)]
    public async Task<ActionResult<ProspectMapResponse>> GetMap(
        [FromQuery] DateOnly? createdFrom = null,
        [FromQuery] DateOnly? createdTo = null,
        [FromQuery] Guid? ownerUserId = null,
        CancellationToken cancellationToken = default)
    {
        if (createdFrom > createdTo)
            return BadRequest(new { message = "Created date From cannot be after To." });

        var result = await repository.GetPageAsync(
            1, 1000, null, null, "name", null,
            createdFrom, createdTo, null, null, null, ownerUserId, cancellationToken);
        var points = new List<ProspectMapPointResponse>(result.Items.Count);
        var omitted = 0;
        foreach (var prospect in result.Items)
        {
            if (prospect.Latitude is not { } latitude || prospect.Longitude is not { } longitude)
            {
                omitted++;
                continue;
            }
            points.Add(new(
                prospect.Id, prospect.Name, prospect.Type, prospect.Status, prospect.Zipcode ?? "",
                prospect.Address, prospect.Website, latitude, longitude));
        }
        return Ok(new ProspectMapResponse(points, omitted));
    }

    [HttpPatch("{id:long}/status")]
    [Authorize(Policy = "module:prospects")]
    [Authorize(Policy = "prospects.update")]
    [ProducesResponseType<ProspectResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    public async Task<ActionResult<ProspectResponse>> UpdateStatus(
        long id,
        UpdateProspectStatusRequest request,
        CancellationToken cancellationToken)
    {
        if (id < 1) return BadRequest(new { message = "A valid numeric prospect ID is required." });
        var status = request.Status?.Trim();
        if (string.IsNullOrEmpty(status))
            return BadRequest(new { message = "Status cannot be empty." });
        if (status is not ("Queued" or "Email Sent" or "Email Opened" or "Converted" or "Removed"))
            return BadRequest(new { message = "Status must be Queued, Email Sent, Email Opened, Converted, or Removed." });

        var prospect = await repository.UpdateStatusAsync(id, status, CurrentActor(), cancellationToken);
        if(prospect is not null&&status is ("Converted" or "Removed")&&campaigns is not null&&tenantAccessor is not null)
            await campaigns.StopAsync(tenantAccessor.RequireCurrent().CompanyId,id,status.ToLowerInvariant(),$"Prospect was {status.ToLowerInvariant()}.",cancellationToken);
        return prospect is null
            ? NotFound(new { message = $"Prospect with ID {id} was not found." })
            : Ok(prospect);
    }

    [HttpPatch("{id:long}/email-content")]
    [Authorize(Policy = "module:prospects")]
    [Authorize(Policy = "prospects.update")]
    [ProducesResponseType<ProspectEmailContentResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    public async Task<ActionResult<ProspectEmailContentResponse>> UpdateEmailContent(
        long id,
        UpdateProspectEmailContentRequest request,
        CancellationToken cancellationToken)
    {
        if (id < 1) return BadRequest(new { message = "A valid numeric prospect ID is required." });
        if (string.IsNullOrWhiteSpace(request.EmailSubject))
            return BadRequest(new { message = "Email subject is required." });
        if (string.IsNullOrWhiteSpace(request.EmailBody))
            return BadRequest(new { message = "Email body is required." });

        var content = await repository.UpdateEmailContentAsync(
            id,
            request.EmailSubject,
            request.EmailBody,
            cancellationToken);

        return content is null
            ? NotFound(new { message = $"Prospect with ID {id} was not found." })
            : Ok(content);
    }

    [HttpDelete("{id:long}")]
    [Authorize(Policy = "module:prospects")]
    [Authorize(Policy = "prospects.update")]
    public async Task<IActionResult> Remove(long id,CancellationToken cancellationToken)
    {
        if(id<1)return BadRequest(new{message="A valid numeric prospect ID is required."});
        var prospect=await repository.UpdateStatusAsync(id,"Removed",CurrentActor(),cancellationToken);
        if(prospect is null)return NotFound(new{message=$"Prospect with ID {id} was not found."});
        if(campaigns is not null&&tenantAccessor is not null)await campaigns.StopAsync(tenantAccessor.RequireCurrent().CompanyId,id,"removed","Prospect was removed.",cancellationToken);
        return NoContent();
    }

    private string CurrentActor() => User.FindFirstValue("name")
        ?? User.FindFirstValue("username")
        ?? User.FindFirstValue(ClaimTypes.Email)
        ?? "Authenticated user";
}
