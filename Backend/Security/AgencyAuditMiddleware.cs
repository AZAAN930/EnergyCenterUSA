using System.Security.Claims;
using Backend.Data;
using Microsoft.Data.SqlClient;

namespace Backend.Security;

internal sealed class AgencyAuditMiddleware(RequestDelegate next, ILogger<AgencyAuditMiddleware> logger)
{
    public async Task InvokeAsync(HttpContext httpContext, ITenantContextAccessor tenantAccessor, SqlConnectionFactory factory)
    {
        await next(httpContext);
        if (httpContext.User.Identity?.IsAuthenticated != true
            || !httpContext.Request.Path.StartsWithSegments("/api")
            || httpContext.Request.Path.StartsWithSegments("/api/auth")
            || httpContext.Request.Path.StartsWithSegments("/api/internal")) return;

        TenantContext tenant;
        try { tenant = tenantAccessor.RequireCurrent(); }
        catch (InvalidOperationException) { return; }

        var idValue = httpContext.User.FindFirstValue(System.IdentityModel.Tokens.Jwt.JwtRegisteredClaimNames.Sub)
            ?? httpContext.User.FindFirstValue(ClaimTypes.NameIdentifier);
        if (!Guid.TryParse(idValue, out var actorId)) return;

        var method = httpContext.Request.Method.ToUpperInvariant();
        var status = httpContext.Response.StatusCode;
        // Successful reads are ordinary UI traffic. Failed reads remain useful
        // operational events, while mutations form the actual audit trail.
        if (method is "GET" or "HEAD" or "OPTIONS" && status < 400) return;

        var resource = DescribeResource(httpContext.Request.Path);
        var action = status >= 400
            ? $"{resource} request failed"
            : method switch
            {
                "POST" => $"{resource} created or action started",
                "PUT" or "PATCH" => $"{resource} updated",
                "DELETE" => $"{resource} removed or disabled",
                _ => $"{resource} request failed"
            };
        var severity = status >= 500 ? "critical" : status >= 400 ? "warning" : "info";

        try
        {
            const string sql = "INSERT auth.platform_audit_logs(company_id,actor_user_id,actor,action,target,http_method,status_code,severity,ip_address,user_agent) VALUES(@company,@actorId,@actor,@action,@target,@method,@status,@severity,@ip,@agent);";
            await using var connection = factory.CreateConnection();
            await connection.OpenAsync(CancellationToken.None);
            await using var command = new SqlCommand(sql, connection);
            var agent = httpContext.Request.Headers.UserAgent.ToString();
            command.Parameters.AddWithValue("@company", tenant.CompanyId);
            command.Parameters.AddWithValue("@actorId", actorId);
            command.Parameters.AddWithValue("@actor", httpContext.User.FindFirstValue("username") ?? httpContext.User.Identity.Name ?? "Authenticated user");
            command.Parameters.AddWithValue("@action", action);
            command.Parameters.AddWithValue("@target", DescribeTarget(httpContext.Request.Path, status));
            command.Parameters.AddWithValue("@method", method);
            command.Parameters.AddWithValue("@status", status);
            command.Parameters.AddWithValue("@severity", severity);
            command.Parameters.AddWithValue("@ip", (object?)httpContext.Connection.RemoteIpAddress?.ToString() ?? DBNull.Value);
            command.Parameters.AddWithValue("@agent", string.IsNullOrEmpty(agent) ? DBNull.Value : (object)agent[..Math.Min(500, agent.Length)]);
            await command.ExecuteNonQueryAsync(CancellationToken.None);
        }
        catch (Exception exception)
        {
            logger.LogError(exception, "Agency audit event could not be persisted for {Method} {Path}.", method, httpContext.Request.Path);
        }
    }

    private static string DescribeResource(PathString path)
    {
        var segment = path.Value?.Split('/', StringSplitOptions.RemoveEmptyEntries).Skip(1).FirstOrDefault() ?? "operation";
        return segment.ToLowerInvariant() switch
        {
            "mailboxes" => "Mailbox",
            "prospects" => "Prospect",
            "campaigns" => "Campaign",
            "offers" => "Offer",
            "companies" => "Company",
            "users" => "User",
            "background-services" => "Background service",
            "lead-chat" => "AI assistant",
            "settings" => "Workspace setting",
            _ => string.Join(' ', segment.Split('-', StringSplitOptions.RemoveEmptyEntries).Select(x => char.ToUpperInvariant(x[0]) + x[1..]))
        };
    }

    private static string DescribeTarget(PathString path, int status)
    {
        var resource = DescribeResource(path);
        var identifier = path.Value?.Split('/', StringSplitOptions.RemoveEmptyEntries).LastOrDefault();
        var suffix = Guid.TryParse(identifier, out _) ? $" · {identifier}" : string.Empty;
        return status >= 400 ? $"{resource}{suffix} · HTTP {status}" : $"{resource}{suffix}";
    }
}
