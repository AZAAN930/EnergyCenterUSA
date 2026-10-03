using Backend.Contracts;
using Backend.Data;
using Backend.Hubs;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.SignalR;
using Microsoft.Data.SqlClient;
using Backend.Security;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "module:prospects")]
[Route("api/internal/lead-search/jobs")]
public sealed class InternalLeadSearchController(
    LeadChatOwnershipRepository ownershipRepository,
    ITenantContextAccessor tenantAccessor,
    IHubContext<LeadPulseHub, ILeadPulseClient> hub,
    ILogger<InternalLeadSearchController> logger) : ControllerBase
{
    private static readonly HashSet<string> KnownStatuses = new(StringComparer.OrdinalIgnoreCase)
    {
        "pending", "running", "completed", "partially_completed", "failed", "cancelled"
    };

    [HttpPost("{jobId:guid}/progress")]
    [ProducesResponseType(StatusCodes.Status202Accepted)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    public async Task<IActionResult> PublishProgress(
        Guid jobId,
        LeadSearchJobProgressRequest request,
        CancellationToken cancellationToken)
    {
        if (jobId != request.JobId)
            return BadRequest(new { message = "Route and payload job IDs must match." });
        if (string.IsNullOrWhiteSpace(request.EventId)
            || request.EventId.Length > 128
            || request.EventId != request.EventId.Trim())
            return BadRequest(new { message = "A valid event ID is required." });
        if (!KnownStatuses.Contains(request.Status))
            return BadRequest(new { message = "Job status is not recognized." });
        if (request.TargetLeads < 0 || request.VerifiedLeads < 0 || request.ReservedLeads < 0
            || request.DeliveredLeads < 0 || request.SerperRequests < 0
            || request.TotalZips < 0 || request.ExhaustedZips < 0)
            return BadRequest(new { message = "Progress counters cannot be negative." });
        if (request.CurrentZip?.Length > 32)
            return BadRequest(new { message = "Current ZIP is too long." });
        if (request.FailureSummary?.Length > 1000)
            return BadRequest(new { message = "Failure summary is too long." });
        if (request.OccurredAt == default)
            return BadRequest(new { message = "Occurred time is required." });

        try
        {
            var ownerUserId = await ownershipRepository.GetJobOwnerAsync(jobId, cancellationToken);
            if (ownerUserId is null)
            {
                logger.LogWarning("No owner exists for lead job {JobId}; progress was not broadcast.", jobId);
                return NotFound(new { message = "The requested lead job was not found." });
            }

            var progress = new LeadSearchJobProgressEvent(
                request.EventId,
                "LeadSearchJobProgress",
                request.OccurredAt,
                request.JobId,
                request.Status.ToLowerInvariant(),
                request.TargetLeads,
                request.VerifiedLeads,
                request.ReservedLeads,
                request.DeliveredLeads,
                request.SerperRequests,
                request.CurrentZip,
                request.TotalZips,
                request.ExhaustedZips,
                request.FailureSummary);
            await hub.Clients
                .Group(LeadPulseHub.UserGroup(tenantAccessor.RequireCurrent().CompanyId,ownerUserId.Value))
                .LeadSearchJobProgress(progress);
            return Accepted();
        }
        catch (SqlException exception)
        {
            logger.LogError(exception, "Lead job ownership lookup failed for {JobId}.", jobId);
            return StatusCode(
                StatusCodes.Status503ServiceUnavailable,
                new { message = "Lead job access could not be verified." });
        }
    }
}
