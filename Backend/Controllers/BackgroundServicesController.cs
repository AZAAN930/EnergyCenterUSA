using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text.Json;
using System.Text.Json.Nodes;
using Backend.Contracts;
using Backend.Data;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "active-session")]
[Route("api/background-services")]
public sealed class BackgroundServicesController(
    BackgroundServicesRepository repository,
    DndEmailsRepository dndEmails,
    BackgroundWebhookDispatcher dispatcher,
    IHttpClientFactory httpClientFactory,
    IConfiguration configuration,
    ILogger<BackgroundServicesController> logger) : ControllerBase
{
    [HttpGet]
    [Authorize(Roles = "super_admin")]
    [ProducesResponseType<BackgroundServicesConfigurationResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    public async Task<ActionResult<BackgroundServicesConfigurationResponse>> Get(
        CancellationToken cancellationToken) =>
        Ok(await repository.GetConfigurationAsync(cancellationToken));

    [HttpPut]
    [Authorize(Roles = "super_admin")]
    [ProducesResponseType<BackgroundServicesConfigurationResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType(StatusCodes.Status403Forbidden)]
    public async Task<ActionResult<BackgroundServicesConfigurationResponse>> Update(
        UpdateBackgroundServicesRequest request,
        CancellationToken cancellationToken)
    {
        if (!TryValidateWebhookUrl(request.ScraperWebhookUrl, out var scraperUrl))
            return BadRequest(new { message = "Enter a valid HTTP or HTTPS Scraper webhook URL." });
        if (!TryValidateWebhookUrl(request.SendEmailWebhookUrl, out var sendEmailUrl))
            return BadRequest(new { message = "Enter a valid HTTP or HTTPS Send Email webhook URL." });
        if (!TryCurrentUserId(out var userId)) return Unauthorized();

        var configuration = await repository.UpdateAsync(
            request with
            {
                ScraperWebhookUrl = scraperUrl,
                SendEmailWebhookUrl = sendEmailUrl
            },
            userId,
            cancellationToken);
        return Ok(configuration);
    }

    [HttpPost("scraper/dispatch")]
    [Authorize(Policy = "module:scraper")]
    [ProducesResponseType(StatusCodes.Status204NoContent)]
    [ProducesResponseType(StatusCodes.Status502BadGateway)]
    [ProducesResponseType(StatusCodes.Status504GatewayTimeout)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    public Task<IActionResult> DispatchScraper(
        [FromBody] JsonElement payload,
        CancellationToken cancellationToken) =>
        Dispatch(BackgroundServicesRepository.ScraperCode, payload, cancellationToken);

    [HttpPost("send-email/dispatch")]
    [Authorize(Policy = "module:prospects")]
    [ProducesResponseType(StatusCodes.Status204NoContent)]
    [ProducesResponseType(StatusCodes.Status502BadGateway)]
    [ProducesResponseType(StatusCodes.Status504GatewayTimeout)]
    [ProducesResponseType(StatusCodes.Status503ServiceUnavailable)]
    public async Task<IActionResult> DispatchSendEmail(
        [FromBody] JsonElement payload,
        CancellationToken cancellationToken)
    {
        if(payload.ValueKind!=JsonValueKind.Object||!payload.TryGetProperty("email",out var emailValue)||string.IsNullOrWhiteSpace(emailValue.GetString()))return BadRequest(new{message="A recipient email is required."});
        if(await dndEmails.IsSuppressedAsync(emailValue.GetString()!,cancellationToken))return Conflict(new{message="This recipient has unsubscribed and is blocked from marketing emails."});
        var enriched=JsonNode.Parse(payload.GetRawText())!.AsObject();
        var portalBase=(configuration["Unsubscribe:ServiceBaseUrl"]??"http://localhost:5090").TrimEnd('/');
        var portalKey=configuration["Unsubscribe:ApiKey"];
        if(!string.IsNullOrWhiteSpace(portalKey))
        {
            var client=httpClientFactory.CreateClient("background-webhooks");
            using var request=new HttpRequestMessage(HttpMethod.Post,$"{portalBase}/api/links");
            request.Headers.Add("X-Unsubscribe-Api-Key",portalKey);
            request.Content=JsonContent.Create(new{email=emailValue.GetString(),prospectId=enriched["id"]?.GetValue<long?>()});
            using var response=await client.SendAsync(request,cancellationToken);response.EnsureSuccessStatusCode();
            var link=await response.Content.ReadFromJsonAsync<JsonObject>(cancellationToken);
            enriched["unsubscribeUrl"]=link?["unsubscribeUrl"]?.GetValue<string>();
        }
        using var document=JsonDocument.Parse(enriched.ToJsonString());
        return await Dispatch(BackgroundServicesRepository.SendEmailCode,document.RootElement.Clone(),cancellationToken);
    }

    private async Task<IActionResult> Dispatch(
        string serviceCode,
        JsonElement payload,
        CancellationToken cancellationToken)
    {
        if (payload.ValueKind != JsonValueKind.Object)
            return BadRequest(new { message = "The webhook payload must be a JSON object." });

        try
        {
            await dispatcher.DispatchAsync(serviceCode, payload, cancellationToken);
            return NoContent();
        }
        catch (InvalidOperationException exception)
        {
            logger.LogWarning(exception, "Background service {ServiceCode} is not configured.", serviceCode);
            return StatusCode(
                StatusCodes.Status503ServiceUnavailable,
                new { message = "The requested background service is not configured." });
        }
        catch (OperationCanceledException exception) when (!cancellationToken.IsCancellationRequested)
        {
            logger.LogWarning(exception, "Background service {ServiceCode} timed out.", serviceCode);
            return StatusCode(
                StatusCodes.Status504GatewayTimeout,
                new { message = "The configured background service timed out." });
        }
        catch (HttpRequestException exception)
        {
            logger.LogWarning(exception, "Background service {ServiceCode} could not be reached.", serviceCode);
            return StatusCode(
                StatusCodes.Status502BadGateway,
                new { message = "The configured background service could not be reached." });
        }
    }

    private bool TryCurrentUserId(out Guid userId)
    {
        var idValue = User.FindFirstValue(JwtRegisteredClaimNames.Sub)
            ?? User.FindFirstValue(ClaimTypes.NameIdentifier);
        return Guid.TryParse(idValue, out userId);
    }

    private static bool TryValidateWebhookUrl(string? value, out string normalizedUrl)
    {
        normalizedUrl = value?.Trim() ?? string.Empty;
        return Uri.TryCreate(normalizedUrl, UriKind.Absolute, out var uri)
            && (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps)
            && !string.IsNullOrWhiteSpace(uri.Host)
            && normalizedUrl.Length <= 2048;
    }
}
