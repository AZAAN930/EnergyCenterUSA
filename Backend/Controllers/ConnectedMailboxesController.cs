using System.Net.Mail;
using System.Security.Cryptography;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Backend.Services;
using MailKit.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "active-session")]
[Route("api/mailboxes")]
public sealed class ConnectedMailboxesController(
    ConnectedMailboxRepository repository,
    MailboxConnectionTester connectionTester,
    ILogger<ConnectedMailboxesController> logger) : ControllerBase
{
    private static readonly SemaphoreSlim ConnectivityCheckLimit = new(2);

    [HttpGet]
    [Authorize(Policy = "mailboxes:read")]
    public async Task<ActionResult<IReadOnlyList<ConnectedMailboxResponse>>> GetAll(
        CancellationToken cancellationToken,
        [FromQuery] bool checkConnectivity = false)
    {
        var mailboxes = await repository.GetAllAsync(cancellationToken);
        if (!checkConnectivity) return Ok(mailboxes);

        return Ok(await Task.WhenAll(mailboxes.Select(mailbox => CheckConnectivityAsync(
            mailbox,
            repository.GetConnectionSettingsAsync,
            connectionTester.TestAsync,
            cancellationToken))));
    }

    [HttpPost]
    [Authorize(Roles = "super_admin")]
    public async Task<ActionResult<ConnectedMailboxResponse>> Connect(
        ConnectConnectedMailboxRequest request,
        CancellationToken cancellationToken)
    {
        var error = Validate(request);
        if (request.DailySendingLimit is < 1 or > 100000)
            return BadRequest(new { message = "Daily sending limit must be between 1 and 100,000." });
        if (error is not null) return BadRequest(new { message = error });
        if (!AuthenticatedUserIdentity.TryGetUserId(User, out var userId)) return Unauthorized();

        var smtpUsername = request.UseImapCredentials
            ? request.ImapUsername
            : request.SmtpUsername!;
        var smtpPassword = request.UseImapCredentials
            ? request.ImapPassword
            : request.SmtpPassword!;
        try
        {
            await connectionTester.TestAsync(new(
                Guid.Empty, request.EmailAddress.Trim(), request.SenderName.Trim(),
                request.ImapHost.Trim(), request.ImapPort, request.ImapSecurity,
                request.ImapUsername.Trim(), request.ImapPassword,
                request.SmtpHost.Trim(), request.SmtpPort, request.SmtpSecurity,
                smtpUsername.Trim(), smtpPassword), cancellationToken);
        }
        catch (AuthenticationException)
        {
            return BadRequest(new { message = "The mail server rejected the mailbox credentials." });
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            return StatusCode(StatusCodes.Status504GatewayTimeout,
                new { message = "The mailbox connection test timed out." });
        }
        catch (Exception exception) when (
            exception is IOException or System.Net.Sockets.SocketException or SslHandshakeException)
        {
            return BadRequest(new { message = "The IMAP or SMTP server could not be reached securely." });
        }

        try
        {
            var mailbox = await repository.CreateAsync(request, userId, cancellationToken);
            return CreatedAtAction(nameof(GetAll), new { id = mailbox.Id }, mailbox);
        }
        catch (SqlException exception) when (exception.Number is 2601 or 2627)
        {
            return Conflict(new { message = "That mailbox is already assigned to a company." });
        }
        catch (SqlException exception) when (exception.Number == 51021)
        {
            return Conflict(new { message = exception.Message });
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception exception)
        {
            var reference = HttpContext.TraceIdentifier;
            var category = exception switch
            {
                CryptographicException => "credential_encryption",
                SqlException => "database",
                _ => "server"
            };
            var databaseCode = exception is SqlException sqlException
                ? sqlException.Number
                : (int?)null;
            logger.LogError(exception,
                "Mailbox {MailboxEmail} passed IMAP/SMTP verification but could not be saved ({Category}). Reference {Reference}.",
                request.EmailAddress.Trim().ToLowerInvariant(), category, reference);
            return StatusCode(StatusCodes.Status500InternalServerError, new
            {
                message = "The mailbox passed its connection tests, but the server could not save the refreshed credentials.",
                category,
                databaseCode,
                reference
            });
        }
    }

    [HttpPatch("{id:guid}")]
    [Authorize(Roles = "super_admin")]
    public async Task<IActionResult> Update(
        Guid id,
        UpdateConnectedMailboxRequest request,
        CancellationToken cancellationToken)
    {
        if (request.DailySendingLimit is < 1 or > 100000
            || request.Status is not ("connected" or "disabled"))
            return BadRequest(new { message = "Enter a valid daily limit and mailbox status." });
        try
        {
            return await repository.UpdateAsync(id, request, cancellationToken)
                ? NoContent()
                : NotFound();
        }
        catch (SqlException exception) when (exception.Number == 51020)
        {
            return Conflict(new { message = exception.Message });
        }
    }
    [HttpDelete("{id:guid}")]
    [Authorize(Roles = "super_admin")]
    public async Task<IActionResult> Delete(Guid id, CancellationToken cancellationToken) =>
        await repository.DeleteAsync(id, cancellationToken) ? NoContent() : NotFound();

    internal static string? Validate(ConnectConnectedMailboxRequest request)
    {
        if (!MailAddress.TryCreate(request.EmailAddress?.Trim(), out _)
            || request.EmailAddress.Trim().Length > 320)
            return "Enter a valid mailbox email address.";
        if (string.IsNullOrWhiteSpace(request.SenderName) || request.SenderName.Trim().Length > 200)
            return "Sender name is required and cannot exceed 200 characters.";
        if (!ValidHost(request.ImapHost) || !ValidHost(request.SmtpHost))
            return "Enter valid IMAP and SMTP host names.";
        if (request.ImapPort is < 1 or > 65535 || request.SmtpPort is < 1 or > 65535)
            return "IMAP and SMTP ports must be between 1 and 65535.";
        if (!ValidSecurity(request.ImapSecurity) || !ValidSecurity(request.SmtpSecurity))
            return "Select SSL/TLS or STARTTLS for both connections.";
        if (string.IsNullOrWhiteSpace(request.ImapUsername) || string.IsNullOrEmpty(request.ImapPassword))
            return "IMAP username and password are required.";
        if (!request.UseImapCredentials
            && (string.IsNullOrWhiteSpace(request.SmtpUsername)
                || string.IsNullOrEmpty(request.SmtpPassword)))
            return "SMTP username and password are required.";
        return null;
    }

    private static bool ValidSecurity(string? value) => value is "ssl_tls" or "starttls";
    private static bool ValidHost(string? value) =>
        Uri.CheckHostName(value?.Trim() ?? string.Empty) is UriHostNameType.Dns or UriHostNameType.IPv4 or UriHostNameType.IPv6;

    internal static async Task<ConnectedMailboxResponse> CheckConnectivityAsync(
        ConnectedMailboxResponse mailbox,
        Func<Guid, CancellationToken, Task<MailboxConnectionSettings?>> getSettings,
        Func<MailboxConnectionSettings, CancellationToken, Task> testConnection,
        CancellationToken cancellationToken)
    {
        if (mailbox.Status != "connected")
            return mailbox with { ConnectivityStatus = "disconnected" };

        await ConnectivityCheckLimit.WaitAsync(cancellationToken);
        try
        {
            MailboxConnectionSettings? settings;
            try
            {
                settings = await getSettings(mailbox.Id, cancellationToken);
            }
            catch (CryptographicException)
            {
                return mailbox with { ConnectivityStatus = "disconnected", ConnectivityIssue = "credential_encryption" };
            }
            if (settings is null)
                return mailbox with { ConnectivityStatus = "disconnected", ConnectivityIssue = "mailbox_unavailable" };

            try
            {
                await testConnection(settings, cancellationToken);
                return mailbox with { ConnectivityStatus = "connected", ConnectivityIssue = null };
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
            {
                throw;
            }
            catch (AuthenticationException)
            {
                return mailbox with { ConnectivityStatus = "disconnected", ConnectivityIssue = "authentication_failed" };
            }
            catch (OperationCanceledException)
            {
                return mailbox with { ConnectivityStatus = "disconnected", ConnectivityIssue = "timeout" };
            }
            catch (Exception exception) when (
                exception is IOException or System.Net.Sockets.SocketException or SslHandshakeException)
            {
                return mailbox with { ConnectivityStatus = "disconnected", ConnectivityIssue = "provider_unavailable" };
            }
            catch (Exception)
            {
                return mailbox with { ConnectivityStatus = "disconnected", ConnectivityIssue = "check_failed" };
            }
        }
        finally
        {
            ConnectivityCheckLimit.Release();
        }
    }
}
