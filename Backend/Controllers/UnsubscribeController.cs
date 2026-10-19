using System.Net.Mail;
using Backend.Data;
using Backend.Services;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;
using Microsoft.Data.SqlClient;
using Microsoft.AspNetCore.DataProtection;

namespace Backend.Controllers;

[ApiController]
[Route("api/unsubscribe")]
public sealed class UnsubscribeController(SqlConnectionFactory connectionFactory,IDataProtectionProvider dataProtection,CampaignMessageRepository campaigns,UnsubscribeTokenService unsubscribeTokens) : ControllerBase
{
    [HttpGet("branding")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> Branding([FromQuery] string? token,[FromQuery] string? tenant,CancellationToken cancellationToken)
    {
        var target=await ResolveTargetAsync(token,null,tenant,cancellationToken);
        if(target is null)
            return BadRequest(new { message = "Use the unsubscribe link included in your email." });

        await using var connection = connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        const string sql = """
            SELECT name, logo_data_url, dashboard_theme
            FROM auth.companies
            WHERE id=@companyId AND status <> 'deactivated';
            """;
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@companyId",target.CompanyId);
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
        var target=await ResolveTargetAsync(request.Token,request.Email,request.TenantToken,cancellationToken);
        if(target is null)return BadRequest(new { message = "Use the unsubscribe link included in your email." });
        return await UnsubscribeAsync(target,request.Token is null?"Public form":"Email link","Recipient unsubscribed",cancellationToken);
    }

    [HttpPost("one-click")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> OneClick(
        [FromQuery] string? token,
        [FromQuery] string? email,
        [FromQuery] string? tenant,
        CancellationToken cancellationToken)
    {
        var target=await ResolveTargetAsync(token,email,tenant,cancellationToken);
        if(target is null)return BadRequest(new { message = "The unsubscribe link is invalid." });
        return await UnsubscribeAsync(target,"One-click header","One-click unsubscribe",cancellationToken);
    }

    [HttpPost("feedback")]
    [EnableRateLimiting("public-unsubscribe")]
    public async Task<IActionResult> Feedback(UnsubscribeFeedbackRequest request,CancellationToken cancellationToken)
    {
        var allowed=new HashSet<string>(StringComparer.Ordinal){"too_many","not_relevant","never_signed_up","not_interested","other"};
        var code=request.FeedbackCode?.Trim().ToLowerInvariant();
        if(code is null||!allowed.Contains(code))return BadRequest(new{message="Choose a feedback option."});
        var text=request.FeedbackText?.Trim();
        if(text?.Length>500)return BadRequest(new{message="Feedback must be 500 characters or fewer."});
        if(code!="other")text=null;
        var target=await ResolveTargetAsync(request.Token,null,null,cancellationToken);
        if(target is null)return BadRequest(new{message="This feedback link is invalid."});
        await using var connection=connectionFactory.CreateConnection();await connection.OpenAsync(cancellationToken);
        const string sql="""
            UPDATE lead_management.unsubscribe_emails
            SET feedback_code=@code,feedback_text=@text,feedback_at=SYSUTCDATETIME(),
                campaign_id=COALESCE(campaign_id,@campaignId),message_id=COALESCE(message_id,@messageId)
            WHERE company_id=@companyId AND email=@email AND resubscribed_at IS NULL;
            """;
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",target.CompanyId);command.Parameters.AddWithValue("@email",target.Email);
        command.Parameters.AddWithValue("@code",code);command.Parameters.AddWithValue("@text",(object?)text??DBNull.Value);
        command.Parameters.AddWithValue("@campaignId",(object?)target.CampaignId??DBNull.Value);command.Parameters.AddWithValue("@messageId",(object?)target.MessageId??DBNull.Value);
        return await command.ExecuteNonQueryAsync(cancellationToken)==0
            ? Conflict(new{message="Unsubscribe before sharing feedback."})
            : Ok(new{message="Thank you for your feedback."});
    }

    private async Task<IActionResult> UnsubscribeAsync(
        UnsubscribeTarget target,
        string source,
        string? reason,
        CancellationToken cancellationToken)
    {
        await using var connection = connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(cancellationToken);

        const string sql = """
            DECLARE @prospect bigint = (
                SELECT TOP (1) id
                FROM lead_management.prospects
                WHERE company_id=@companyId AND normalized_email=@email
                ORDER BY id DESC
            );

            IF NOT EXISTS (
                SELECT 1
                FROM lead_management.unsubscribe_emails
                WHERE company_id=@companyId AND email = @email AND resubscribed_at IS NULL
            )
                INSERT INTO lead_management.unsubscribe_emails
                    (company_id,email,prospect_id,source,reason,ip_address,user_agent,token_id,campaign_id,message_id)
                VALUES
                    (@companyId,@email,@prospect,@source,@reason,@ip,@agent,NEWID(),@campaignId,@messageId);
            ELSE
                UPDATE lead_management.unsubscribe_emails
                SET campaign_id=COALESCE(campaign_id,@campaignId),message_id=COALESCE(message_id,@messageId)
                WHERE company_id=@companyId AND email=@email AND resubscribed_at IS NULL;

            UPDATE lead_management.prospects
            SET email_opted_out = 1,
                email_opted_out_at = COALESCE(email_opted_out_at, SYSUTCDATETIME()),
                updated_at = SYSUTCDATETIME()
            WHERE company_id=@companyId AND LOWER(email) = @email;
            """;

        await using var command = new SqlCommand(sql, connection, transaction);
        command.Parameters.AddWithValue("@companyId",target.CompanyId);
        command.Parameters.AddWithValue("@email",target.Email);
        command.Parameters.AddWithValue("@source",source);
        command.Parameters.AddWithValue("@campaignId",(object?)target.CampaignId??DBNull.Value);
        command.Parameters.AddWithValue("@messageId",(object?)target.MessageId??DBNull.Value);
        command.Parameters.AddWithValue("@reason",
            string.IsNullOrWhiteSpace(reason) ? DBNull.Value : reason.Trim());
        command.Parameters.AddWithValue("@ip",
            (object?)HttpContext.Connection.RemoteIpAddress?.ToString() ?? DBNull.Value);
        var userAgent = Request.Headers.UserAgent.ToString();
        command.Parameters.AddWithValue("@agent", userAgent[..Math.Min(500, userAgent.Length)]);

        await command.ExecuteNonQueryAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        await campaigns.StopByEmailAsync(target.CompanyId,target.Email,"unsubscribed","Recipient unsubscribed from marketing email.",cancellationToken);

        return Ok(new { message = "This email address has been unsubscribed successfully." });
    }

    private async Task<UnsubscribeTarget?> ResolveTargetAsync(string? token,string? legacyEmail,string? legacyTenant,CancellationToken cancellationToken)
    {
        if(unsubscribeTokens.TryRead(token,out var protectedTarget))
        {
            if(protectedTarget.Kind=="email")return new(protectedTarget.CompanyId!.Value,protectedTarget.Email!,null,null);
            await using var connection=connectionFactory.CreateConnection();await connection.OpenAsync(cancellationToken);
            const string sql="""
                SELECT message.company_id,prospect.normalized_email,message.campaign_id,message.id
                FROM lead_management.campaign_messages message
                JOIN lead_management.campaign_enrollments enrollment ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
                JOIN lead_management.prospects prospect ON prospect.company_id=enrollment.company_id AND prospect.id=enrollment.prospect_id
                WHERE message.id=@messageId AND message.sent_at IS NOT NULL;
                """;
            await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@messageId",protectedTarget.MessageId!.Value);
            await using var reader=await command.ExecuteReaderAsync(cancellationToken);
            return await reader.ReadAsync(cancellationToken)?new(reader.GetGuid(0),reader.GetString(1),reader.GetInt64(2),reader.GetInt64(3)):null;
        }
        var email=legacyEmail?.Trim().ToLowerInvariant();
        // shortcut: accept old company-scoped links until already-sent campaigns age out; all new links bind the recipient server-side.
        return TryGetCompanyId(legacyTenant,out var companyId)&&email is { Length:<=320 }&&IsEmail(email)
            ? new(companyId,email,null,null)
            : null;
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

public sealed record DirectUnsubscribeRequest(string? Token,string? Email,string? TenantToken);
public sealed record UnsubscribeFeedbackRequest(string? Token,string? FeedbackCode,string? FeedbackText);
internal sealed record UnsubscribeTarget(Guid CompanyId,string Email,long? CampaignId,long? MessageId);
