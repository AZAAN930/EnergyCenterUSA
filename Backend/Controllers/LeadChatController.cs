using System.Net;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "module:scraper")]
[Route("api/lead-chat")]
public sealed class LeadChatController(
    LeadChatServiceClient serviceClient,
    LeadChatOwnershipRepository ownershipRepository,
    IUserDailyProspectLimitReader userLimitReader,
    ILogger<LeadChatController> logger) : ControllerBase
{
    [HttpGet("quota")]
    [ProducesResponseType<LeadChatQuotaResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status502BadGateway)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    [ProducesResponseType(StatusCodes.Status504GatewayTimeout)]
    public async Task<ActionResult<LeadChatQuotaResponse>> GetQuota(
        CancellationToken cancellationToken)
    {
        if (!TryCurrentUserId(out var userId)) return Unauthorized();
        try
        {
            var dailyLimit = await userLimitReader.GetDailyProspectLimitAsync(
                userId,
                cancellationToken);
            return Ok(await serviceClient.GetDailyQuotaAsync(
                userId,
                dailyLimit,
                cancellationToken));
        }
        catch (LeadEngineResponseException exception)
        {
            logger.LogWarning(
                "Lead service returned HTTP {StatusCode} for daily quota.",
                (int)exception.StatusCode);
            return MapDownstreamError(exception.StatusCode, false);
        }
        catch (SqlException exception)
        {
            logger.LogError(exception, "Daily prospect limit could not be read.");
            return OwnershipUnavailable();
        }
        catch (InvalidOperationException exception)
        {
            logger.LogWarning(exception, "Lead service is not configured.");
            return LeadServiceNotConfigured();
        }
        catch (OperationCanceledException exception) when (!cancellationToken.IsCancellationRequested)
        {
            logger.LogWarning(exception, "Daily prospect quota timed out.");
            return LeadServiceTimedOut();
        }
        catch (HttpRequestException exception)
        {
            logger.LogWarning(exception, "Daily prospect quota failed downstream.");
            return LeadServiceUnavailable();
        }
    }

    [HttpGet("conversations")]
    [Authorize(Policy = "lead_search.conversations.read")]
    [ProducesResponseType<IReadOnlyList<LeadChatConversationSummaryResponse>>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status502BadGateway)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    [ProducesResponseType(StatusCodes.Status504GatewayTimeout)]
    public async Task<ActionResult<IReadOnlyList<LeadChatConversationSummaryResponse>>> GetConversations(
        CancellationToken cancellationToken)
    {
        if (!TryCurrentUserId(out var userId)) return Unauthorized();
        try
        {
            return Ok(await serviceClient.GetConversationsAsync(userId, 10, cancellationToken));
        }
        catch (LeadEngineResponseException exception)
        {
            logger.LogWarning(exception, "Lead service returned HTTP {StatusCode} for conversation history.", (int)exception.StatusCode);
            return MapDownstreamError(exception.StatusCode, false);
        }
        catch (InvalidOperationException exception)
        {
            logger.LogWarning(exception, "Lead service is not configured.");
            return LeadServiceNotConfigured();
        }
        catch (OperationCanceledException exception) when (!cancellationToken.IsCancellationRequested)
        {
            logger.LogWarning(exception, "Lead conversation history timed out.");
            return LeadServiceTimedOut();
        }
        catch (HttpRequestException exception)
        {
            logger.LogWarning(exception, "Lead conversation history failed downstream.");
            return LeadServiceUnavailable();
        }
    }

    [HttpPost("messages")]
    [Authorize(Policy = "lead_search.jobs.create")]
    [ProducesResponseType<LeadChatMessageResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    [ProducesResponseType(StatusCodes.Status409Conflict)]
    [ProducesResponseType(StatusCodes.Status422UnprocessableEntity)]
    [ProducesResponseType(StatusCodes.Status502BadGateway)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    [ProducesResponseType(StatusCodes.Status504GatewayTimeout)]
    public async Task<ActionResult<LeadChatMessageResponse>> SendMessage(
        LeadChatMessageRequest request,
        CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.ClientMessageId))
            return BadRequest(new { message = "Client message ID is required." });
        if (string.IsNullOrWhiteSpace(request.Message))
            return BadRequest(new { message = "Message is required." });
        if (!TryCurrentUserId(out var userId)) return Unauthorized();

        try
        {
            if (request.ConversationId is Guid conversationId
                && !await ownershipRepository.IsConversationOwnerAsync(
                    conversationId,
                    userId,
                    cancellationToken))
                return ConversationNotFound();

            var dailyProspectLimit = await userLimitReader.GetDailyProspectLimitAsync(
                userId,
                cancellationToken);
            var response = await serviceClient.SendMessageAsync(
                request,
                userId,
                cancellationToken,
                dailyProspectLimit);
            if (!await ownershipRepository.RecordConversationOwnerAsync(
                    response.ConversationId,
                    userId,
                    cancellationToken))
            {
                logger.LogWarning(
                    "Lead conversation {ConversationId} has a conflicting ownership record.",
                    response.ConversationId);
                return ConversationNotFound();
            }

            if (response.JobId is Guid jobId
                && !await ownershipRepository.RecordJobOwnerAsync(
                    jobId,
                    userId,
                    cancellationToken))
            {
                logger.LogWarning("Lead job {JobId} has a conflicting ownership record.", jobId);
                return LeadResourceNotFound("The requested lead job was not found.");
            }

            return Ok(response);
        }
        catch (LeadEngineResponseException exception)
        {
            logger.LogWarning(
                "Lead service returned HTTP {StatusCode}.",
                (int)exception.StatusCode);
            return MapDownstreamError(exception.StatusCode, detail: exception.Detail);
        }
        catch (SqlException exception)
        {
            logger.LogError(exception, "Lead chat ownership storage is unavailable.");
            return OwnershipUnavailable();
        }
        catch (InvalidOperationException exception)
        {
            logger.LogWarning(exception, "Lead service is not configured.");
            return StatusCode(
                StatusCodes.Status503ServiceUnavailable,
                new { message = "The lead service is not configured." });
        }
        catch (OperationCanceledException exception) when (!cancellationToken.IsCancellationRequested)
        {
            logger.LogWarning(exception, "Lead service request timed out.");
            return StatusCode(
                StatusCodes.Status504GatewayTimeout,
                new { message = "The lead service timed out." });
        }
        catch (HttpRequestException exception)
        {
            logger.LogWarning(exception, "Lead service could not be reached or returned an invalid response.");
            return StatusCode(
                StatusCodes.Status502BadGateway,
                new { message = "The lead service could not be reached." });
        }
    }

    [HttpGet("conversations/{conversationId:guid}")]
    [Authorize(Policy = "lead_search.conversations.read")]
    [ProducesResponseType<LeadChatConversationRecoveryResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    [ProducesResponseType(StatusCodes.Status502BadGateway)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    [ProducesResponseType(StatusCodes.Status504GatewayTimeout)]
    public async Task<ActionResult<LeadChatConversationRecoveryResponse>> GetConversation(
        Guid conversationId,
        CancellationToken cancellationToken)
    {
        if (!TryCurrentUserId(out var userId)) return Unauthorized();
        try
        {
            if (!await ownershipRepository.IsConversationOwnerAsync(
                    conversationId,
                    userId,
                    cancellationToken))
                return ConversationNotFound();

            var response = await serviceClient.GetConversationAsync(conversationId, cancellationToken);
            if (response.JobId is Guid jobId
                && !await ownershipRepository.IsJobOwnerAsync(jobId, userId, cancellationToken))
                return ConversationNotFound();

            return Ok(response);
        }
        catch (LeadEngineResponseException exception)
        {
            logger.LogWarning(
                "Lead service returned HTTP {StatusCode} for conversation recovery.",
                (int)exception.StatusCode);
            return MapDownstreamError(exception.StatusCode, false);
        }
        catch (SqlException exception)
        {
            logger.LogError(exception, "Lead chat ownership storage is unavailable.");
            return OwnershipUnavailable();
        }
        catch (InvalidOperationException exception)
        {
            logger.LogWarning(exception, "Lead service is not configured.");
            return LeadServiceNotConfigured();
        }
        catch (OperationCanceledException exception) when (!cancellationToken.IsCancellationRequested)
        {
            logger.LogWarning(exception, "Lead conversation recovery timed out.");
            return LeadServiceTimedOut();
        }
        catch (HttpRequestException exception)
        {
            logger.LogWarning(exception, "Lead conversation recovery failed downstream.");
            return LeadServiceUnavailable();
        }
    }

    [HttpGet("jobs/{jobId:guid}")]
    [ProducesResponseType<LeadChatJobProgressResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    [ProducesResponseType(StatusCodes.Status502BadGateway)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    [ProducesResponseType(StatusCodes.Status504GatewayTimeout)]
    public async Task<ActionResult<LeadChatJobProgressResponse>> GetJob(
        Guid jobId,
        CancellationToken cancellationToken)
    {
        if (!TryCurrentUserId(out var userId)) return Unauthorized();
        try
        {
            if (!await ownershipRepository.IsJobOwnerAsync(jobId, userId, cancellationToken))
                return LeadResourceNotFound("The requested lead job was not found.");

            return Ok(await serviceClient.GetJobAsync(jobId, cancellationToken));
        }
        catch (LeadEngineResponseException exception)
        {
            logger.LogWarning(
                "Lead service returned HTTP {StatusCode} for job recovery.",
                (int)exception.StatusCode);
            return MapDownstreamError(exception.StatusCode, false, "The requested lead job was not found.");
        }
        catch (SqlException exception)
        {
            logger.LogError(exception, "Lead chat ownership storage is unavailable.");
            return OwnershipUnavailable();
        }
        catch (InvalidOperationException exception)
        {
            logger.LogWarning(exception, "Lead service is not configured.");
            return LeadServiceNotConfigured();
        }
        catch (OperationCanceledException exception) when (!cancellationToken.IsCancellationRequested)
        {
            logger.LogWarning(exception, "Lead job recovery timed out.");
            return LeadServiceTimedOut();
        }
        catch (HttpRequestException exception)
        {
            logger.LogWarning(exception, "Lead job recovery failed downstream.");
            return LeadServiceUnavailable();
        }
    }

    [HttpPost("jobs/{jobId:guid}/cancel")]
    [Authorize(Policy = "lead_search.jobs.cancel")]
    [ProducesResponseType<LeadChatJobProgressResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    [ProducesResponseType(StatusCodes.Status404NotFound)]
    [ProducesResponseType(StatusCodes.Status409Conflict)]
    [ProducesResponseType(StatusCodes.Status502BadGateway)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    [ProducesResponseType(StatusCodes.Status504GatewayTimeout)]
    public async Task<ActionResult<LeadChatJobProgressResponse>> CancelJob(
        Guid jobId,
        CancellationToken cancellationToken)
    {
        if (!TryCurrentUserId(out var userId)) return Unauthorized();
        try
        {
            if (!await ownershipRepository.IsJobOwnerAsync(jobId, userId, cancellationToken))
                return LeadResourceNotFound("The requested lead job was not found.");

            return Ok(await serviceClient.CancelJobAsync(jobId, cancellationToken));
        }
        catch (LeadEngineResponseException exception)
        {
            logger.LogWarning(
                "Lead service returned HTTP {StatusCode} while cancelling a job.",
                (int)exception.StatusCode);
            return MapDownstreamError(exception.StatusCode, false, "The requested lead job was not found.");
        }
        catch (SqlException exception)
        {
            logger.LogError(exception, "Lead chat ownership storage is unavailable.");
            return OwnershipUnavailable();
        }
        catch (InvalidOperationException exception)
        {
            logger.LogWarning(exception, "Lead service is not configured.");
            return LeadServiceNotConfigured();
        }
        catch (OperationCanceledException exception) when (!cancellationToken.IsCancellationRequested)
        {
            logger.LogWarning(exception, "Lead job cancellation timed out.");
            return LeadServiceTimedOut();
        }
        catch (HttpRequestException exception)
        {
            logger.LogWarning(exception, "Lead job cancellation failed downstream.");
            return LeadServiceUnavailable();
        }
    }

    private ObjectResult MapDownstreamError(
        HttpStatusCode statusCode,
        bool isMessageRequest = true,
        string notFoundMessage = "The requested lead conversation was not found.",
        string? detail = null) => statusCode switch
    {
        HttpStatusCode.BadRequest => StatusCode(
            StatusCodes.Status400BadRequest,
            new { message = "The lead service rejected the request." }),
        HttpStatusCode.UnprocessableEntity => StatusCode(
            StatusCodes.Status422UnprocessableEntity,
            new { message = "The lead service could not validate the request." }),
        HttpStatusCode.NotFound => StatusCode(
            StatusCodes.Status404NotFound,
            new { message = notFoundMessage }),
        HttpStatusCode.Conflict => StatusCode(
            StatusCodes.Status409Conflict,
            new
            {
                message = string.IsNullOrWhiteSpace(detail)
                    ? "The lead request conflicts with the current conversation state."
                    : detail
            }),
        HttpStatusCode.ServiceUnavailable => StatusCode(
            StatusCodes.Status503ServiceUnavailable,
            new
            {
                message = isMessageRequest
                    ? "The AI service is temporarily unavailable. Please try again in a moment."
                    : "The lead service is temporarily unavailable."
            }),
        _ => StatusCode(
            StatusCodes.Status502BadGateway,
            new { message = "The lead service returned an unexpected response." })
    };

    private bool TryCurrentUserId(out Guid userId)
        => AuthenticatedUserIdentity.TryGetUserId(User, out userId);

    private ObjectResult ConversationNotFound() =>
        LeadResourceNotFound("The requested lead conversation was not found.");

    private ObjectResult LeadResourceNotFound(string message) =>
        StatusCode(StatusCodes.Status404NotFound, new { message });

    private ObjectResult OwnershipUnavailable() =>
        StatusCode(
            StatusCodes.Status503ServiceUnavailable,
            new { message = "Lead chat access could not be verified." });

    private ObjectResult LeadServiceNotConfigured() =>
        StatusCode(
            StatusCodes.Status503ServiceUnavailable,
            new { message = "The lead service is not configured." });

    private ObjectResult LeadServiceTimedOut() =>
        StatusCode(
            StatusCodes.Status504GatewayTimeout,
            new { message = "The lead service timed out." });

    private ObjectResult LeadServiceUnavailable() =>
        StatusCode(
            StatusCodes.Status502BadGateway,
            new { message = "The lead service could not be reached." });
}
