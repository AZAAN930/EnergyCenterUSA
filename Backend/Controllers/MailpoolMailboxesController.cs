using System.Net.Mail;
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
[Authorize(Roles = "super_admin")]
[Route("api/mailpool-mailboxes")]
public sealed class MailpoolMailboxesController(
    MailpoolMailboxRepository repository,
    MailpoolConnectionTester connectionTester) : ControllerBase
{
    [HttpGet]
    public async Task<ActionResult<IReadOnlyList<MailpoolMailboxResponse>>> GetAll(
        CancellationToken cancellationToken) =>
        Ok(await repository.GetAllAsync(cancellationToken));

    [HttpPost]
    public async Task<ActionResult<MailpoolMailboxResponse>> Connect(
        ConnectMailpoolMailboxRequest request,
        CancellationToken cancellationToken)
    {
        var error = Validate(request);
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
                request.ImapHost.Trim(), request.ImapPort, request.ImapSecurity,
                request.ImapUsername.Trim(), request.ImapPassword,
                request.SmtpHost.Trim(), request.SmtpPort, request.SmtpSecurity,
                smtpUsername.Trim(), smtpPassword), cancellationToken);
            var mailbox = await repository.CreateAsync(request, userId, cancellationToken);
            return CreatedAtAction(nameof(GetAll), new { id = mailbox.Id }, mailbox);
        }
        catch (SqlException exception) when (exception.Number is 2601 or 2627)
        {
            return Conflict(new { message = "That Mailpool mailbox is already connected to this company." });
        }
        catch (AuthenticationException)
        {
            return BadRequest(new { message = "Mailpool rejected the mailbox credentials." });
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            return StatusCode(StatusCodes.Status504GatewayTimeout,
                new { message = "The Mailpool connection test timed out." });
        }
        catch (Exception exception) when (
            exception is IOException or System.Net.Sockets.SocketException or SslHandshakeException)
        {
            return BadRequest(new { message = "The Mailpool IMAP or SMTP server could not be reached securely." });
        }
    }

    [HttpDelete("{id:guid}")]
    public async Task<IActionResult> Delete(Guid id, CancellationToken cancellationToken) =>
        await repository.DeleteAsync(id, cancellationToken) ? NoContent() : NotFound();

    internal static string? Validate(ConnectMailpoolMailboxRequest request)
    {
        if (!MailAddress.TryCreate(request.EmailAddress?.Trim(), out _)
            || request.EmailAddress.Trim().Length > 320)
            return "Enter a valid mailbox email address.";
        if (string.IsNullOrWhiteSpace(request.SenderName) || request.SenderName.Trim().Length > 200)
            return "Sender name is required and cannot exceed 200 characters.";
        if (!ValidHost(request.ImapHost) || !ValidHost(request.SmtpHost))
            return "Enter valid Mailpool IMAP and SMTP host names.";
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
}
