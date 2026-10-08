using System.Data;
using Backend.Data;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;

namespace Backend.Controllers;

[ApiController]
[Route("api/campaign-tracking")]
public sealed class CampaignTrackingController(SqlConnectionFactory factory) : ControllerBase
{
    private static readonly byte[] Pixel=Convert.FromBase64String("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==");

    [HttpGet("open/{token:guid}")]
    public async Task<IActionResult> Open(Guid token,CancellationToken cancellationToken)
    {
        await RecordAsync(token,"open",string.Empty,cancellationToken);
        return File(Pixel,"image/gif");
    }

    [HttpGet("click/{token:guid}")]
    public async Task<IActionResult> Click(Guid token,[FromQuery] string? url,CancellationToken cancellationToken)
    {
        if(string.IsNullOrWhiteSpace(url)||url.Length>512
            || !Uri.TryCreate(url,UriKind.Absolute,out var target)
            || target.Scheme is not ("http" or "https"))return BadRequest(new{message="The tracked link is invalid."});
        await RecordAsync(token,"click",target.ToString(),cancellationToken);
        return Redirect(target.ToString());
    }

    private async Task RecordAsync(Guid token,string eventType,string targetUrl,CancellationToken cancellationToken)
    {
        const string sql="""
            EXEC sys.sp_set_session_context @key=N'app.actor', @value=N'Campaign tracking';
            IF @eventType='open'
                UPDATE prospect
                SET status='Email Opened',opened_at=COALESCE(prospect.opened_at,SYSUTCDATETIME()),updated_at=SYSUTCDATETIME()
                FROM lead_management.prospects prospect
                JOIN lead_management.campaign_enrollments enrollment
                  ON enrollment.company_id=prospect.company_id AND enrollment.prospect_id=prospect.id
                JOIN lead_management.campaign_messages message
                  ON message.company_id=enrollment.company_id AND message.enrollment_id=enrollment.id
                WHERE message.tracking_token=@token AND message.status='sent' AND prospect.status IN ('Queued','Email Sent');
            INSERT lead_management.campaign_tracking_events(company_id,campaign_id,message_id,event_type,target_url,ip_address,user_agent)
            SELECT message.company_id,message.campaign_id,message.id,@eventType,@targetUrl,@ip,@userAgent
            FROM lead_management.campaign_messages message
            WHERE message.tracking_token=@token AND message.status='sent'
              AND NOT EXISTS(
                SELECT 1 FROM lead_management.campaign_tracking_events existing
                WHERE existing.message_id=message.id AND existing.event_type=@eventType AND existing.target_url=@targetUrl);
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(cancellationToken);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.Add("@token",SqlDbType.UniqueIdentifier).Value=token;
        command.Parameters.Add("@eventType",SqlDbType.VarChar,10).Value=eventType;
        command.Parameters.Add("@targetUrl",SqlDbType.NVarChar,512).Value=targetUrl;
        command.Parameters.Add("@ip",SqlDbType.VarChar,64).Value=(object?)HttpContext.Connection.RemoteIpAddress?.ToString()??DBNull.Value;
        var userAgent=Request.Headers.UserAgent.ToString();command.Parameters.Add("@userAgent",SqlDbType.NVarChar,500).Value=userAgent[..Math.Min(500,userAgent.Length)];
        try
        {
            await command.ExecuteNonQueryAsync(cancellationToken);
        }
        catch (SqlException exception) when (exception.Number is 2601 or 2627)
        {
            // The unique event key makes tracking idempotent when clients retry
            // a pixel or redirect concurrently.
        }
    }
}
