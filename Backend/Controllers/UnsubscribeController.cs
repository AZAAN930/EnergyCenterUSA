using System.Net.Mail;
using Backend.Data;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;
using Microsoft.Data.SqlClient;
using Microsoft.AspNetCore.DataProtection;

namespace Backend.Controllers;

[ApiController]
[Route("api/unsubscribe")]
public sealed class UnsubscribeController(SqlConnectionFactory connectionFactory,IDataProtectionProvider dataProtection,CampaignMessageRepository campaigns) : ControllerBase
{
    [HttpGet("branding")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> Branding([FromQuery] string? tenant, CancellationToken cancellationToken)
    {
        if (!TryGetCompanyId(tenant, out var companyId))
            return BadRequest(new { message = "Use the unsubscribe link included in your email." });

        await using var connection = connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        const string sql = """
            SELECT name, logo_data_url, dashboard_theme
            FROM auth.companies
            WHERE id=@companyId AND status <> 'deactivated';
            """;
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@companyId", companyId);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
            return NotFound(new { message = "This unsubscribe link is no longer available." });

        return Ok(new
        {
            name = reader.GetString(0),
            logoDataUrl = reader.IsDBNull(1) ? null : reader.GetString(1),
            theme = reader.IsDBNull(2) ? "emerald" : reader.GetString(2)
        });
    }

    [HttpPost("direct")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> Direct(
        DirectUnsubscribeRequest request,
        CancellationToken cancellationToken)
    {
        var email = request.Email?.Trim().ToLowerInvariant();
        if (string.IsNullOrWhiteSpace(email) || email.Length > 320 || !IsEmail(email))
            return BadRequest(new { message = "Enter a valid email address." });
        return await UnsubscribeAsync(email, request.TenantToken, request.Reason, cancellationToken);
    }

    [HttpPost("one-click")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> OneClick(
        [FromQuery] string? email,
        [FromQuery] string? tenant,
        CancellationToken cancellationToken)
    {
        var normalized = email?.Trim().ToLowerInvariant();
        if (string.IsNullOrWhiteSpace(normalized) || normalized.Length > 320 || !IsEmail(normalized))
            return BadRequest(new { message = "The unsubscribe address is invalid." });
        return await UnsubscribeAsync(normalized, tenant, "One-click unsubscribe", cancellationToken);
    }

    private async Task<IActionResult> UnsubscribeAsync(
        string email,
        string? tenantToken,
        string? reason,
        CancellationToken cancellationToken)
    {
        if (!TryGetCompanyId(tenantToken, out var companyId))
            return BadRequest(new { message = "Use the unsubscribe link included in your email." });

        await using var connection = connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(cancellationToken);

        const string sql = """
            DECLARE @prospect bigint = (
                SELECT TOP (1) id
                FROM lead_management.prospects
                WHERE company_id=@companyId AND LOWER(email) = @email
                ORDER BY id DESC
            );

            IF NOT EXISTS (
                SELECT 1
                FROM lead_management.unsubscribe_emails
                WHERE company_id=@companyId AND email = @email AND resubscribed_at IS NULL
            )
                INSERT INTO lead_management.unsubscribe_emails
                    (company_id,email, prospect_id, source, reason, ip_address, user_agent, token_id)
                VALUES
                    (@companyId,@email, @prospect, 'Public form', @reason, @ip, @agent, NEWID());

            UPDATE lead_management.prospects
            SET email_opted_out = 1,
                email_opted_out_at = COALESCE(email_opted_out_at, SYSUTCDATETIME()),
                updated_at = SYSUTCDATETIME()
            WHERE company_id=@companyId AND LOWER(email) = @email;
            """;

        await using var command = new SqlCommand(sql, connection, transaction);
        command.Parameters.AddWithValue("@companyId",companyId);
        command.Parameters.AddWithValue("@email", email);
        command.Parameters.AddWithValue("@reason",
            string.IsNullOrWhiteSpace(reason) ? DBNull.Value : reason.Trim());
        command.Parameters.AddWithValue("@ip",
            (object?)HttpContext.Connection.RemoteIpAddress?.ToString() ?? DBNull.Value);
        var userAgent = Request.Headers.UserAgent.ToString();
        command.Parameters.AddWithValue("@agent", userAgent[..Math.Min(500, userAgent.Length)]);

        await command.ExecuteNonQueryAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        await campaigns.StopByEmailAsync(companyId,email,"unsubscribed","Recipient unsubscribed from marketing email.",cancellationToken);

        return Ok(new { message = "This email address has been unsubscribed successfully." });
    }

    private bool TryGetCompanyId(string? tenantToken, out Guid companyId)
    {
        companyId = Guid.Empty;
        try
        {
            companyId = Guid.Parse(dataProtection.CreateProtector("ECUSA.Unsubscribe.Company.v1").Unprotect(tenantToken ?? string.Empty));
            return companyId != Guid.Empty;
        }
        catch (Exception exception) when (exception is System.Security.Cryptography.CryptographicException or FormatException)
        {
            return false;
        }
    }

    private static bool IsEmail(string value)
    {
        try
        {
            var parsed = new MailAddress(value);
            return parsed.Address.Equals(value, StringComparison.OrdinalIgnoreCase);
        }
        catch
        {
            return false;
        }
    }
}

public sealed record DirectUnsubscribeRequest(string? Email, string? Reason,string? TenantToken);
