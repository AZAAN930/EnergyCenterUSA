using System.Net.Mail;
using Backend.Data;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;
using Microsoft.Data.SqlClient;

namespace Backend.Controllers;

[ApiController]
[Route("api/unsubscribe")]
public sealed class UnsubscribeController(SqlConnectionFactory connectionFactory) : ControllerBase
{
    [HttpPost("direct")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> Direct(
        DirectUnsubscribeRequest request,
        CancellationToken cancellationToken)
    {
        var email = request.Email?.Trim().ToLowerInvariant();
        if (string.IsNullOrWhiteSpace(email) || email.Length > 320 || !IsEmail(email))
            return BadRequest(new { message = "Enter a valid email address." });

        await using var connection = connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(cancellationToken);

        const string sql = """
            DECLARE @prospect bigint = (
                SELECT TOP (1) id
                FROM lead_management.prospects
                WHERE LOWER(email) = @email
                ORDER BY id DESC
            );

            IF NOT EXISTS (
                SELECT 1
                FROM lead_management.unsubscribe_emails
                WHERE email = @email AND resubscribed_at IS NULL
            )
                INSERT INTO lead_management.unsubscribe_emails
                    (email, prospect_id, source, reason, ip_address, user_agent, token_id)
                VALUES
                    (@email, @prospect, 'Public form', @reason, @ip, @agent, NEWID());

            UPDATE lead_management.prospects
            SET email_opted_out = 1,
                email_opted_out_at = COALESCE(email_opted_out_at, SYSUTCDATETIME()),
                updated_at = SYSUTCDATETIME()
            WHERE LOWER(email) = @email;
            """;

        await using var command = new SqlCommand(sql, connection, transaction);
        command.Parameters.AddWithValue("@email", email);
        command.Parameters.AddWithValue("@reason",
            string.IsNullOrWhiteSpace(request.Reason) ? DBNull.Value : request.Reason.Trim());
        command.Parameters.AddWithValue("@ip",
            (object?)HttpContext.Connection.RemoteIpAddress?.ToString() ?? DBNull.Value);
        var userAgent = Request.Headers.UserAgent.ToString();
        command.Parameters.AddWithValue("@agent", userAgent[..Math.Min(500, userAgent.Length)]);

        await command.ExecuteNonQueryAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);

        return Ok(new { message = "This email address has been unsubscribed successfully." });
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

public sealed record DirectUnsubscribeRequest(string? Email, string? Reason);
