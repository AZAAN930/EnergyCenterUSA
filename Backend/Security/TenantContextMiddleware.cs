using System.Text.Json;
using System.Security.Claims;

namespace Backend.Security;

[AttributeUsage(AttributeTargets.Class | AttributeTargets.Method)]
public sealed class TenantNeutralAttribute : Attribute;

internal sealed class TenantContextMiddleware(
    RequestDelegate next,
    ILogger<TenantContextMiddleware> logger)
{
    internal const string CompanyHeader = "X-Company-Id";

    public async Task InvokeAsync(
        HttpContext httpContext,
        ITenantContextResolver resolver,
        ITenantContextAccessor accessor)
    {
        if (httpContext.User.Identity?.IsAuthenticated != true
            || httpContext.GetEndpoint()?.Metadata.GetMetadata<TenantNeutralAttribute>() is not null)
        {
            await next(httpContext);
            return;
        }

        var selector = ReadSelector(httpContext.Request, out var selectorError);
        if (selectorError)
        {
            await WriteProblemAsync(
                httpContext,
                StatusCodes.Status400BadRequest,
                "invalid_company_selector",
                $"{CompanyHeader} must contain one valid company identifier.");
            return;
        }

        var resolution = await resolver.ResolveAsync(
            httpContext.User,
            selector,
            httpContext.RequestAborted);
        if (resolution.Context is null)
        {
            var (status, code, message) = FailureResponse(resolution.Failure);
            logger.LogWarning(
                "Tenant context resolution denied request {Method} {Path}: {Failure}.",
                httpContext.Request.Method,
                httpContext.Request.Path,
                resolution.Failure);
            await WriteProblemAsync(httpContext, status, code, message);
            return;
        }

        var concreteAccessor = (TenantContextAccessor)accessor;
        concreteAccessor.Set(resolution.Context);
        SynchronizeVerifiedClaims(httpContext.User, resolution.Context);
        try
        {
            await next(httpContext);
        }
        finally
        {
            concreteAccessor.Clear();
        }
    }

    private static void SynchronizeVerifiedClaims(
        ClaimsPrincipal principal,
        TenantContext context)
    {
        if (principal.Identity is not ClaimsIdentity identity) return;

        foreach (var claim in identity.Claims.Where(claim =>
                     claim.Type is "tenant_company_id" or "tenant_role" or "tenant_permission"
                     || (claim.Type == ClaimTypes.Role && claim.Value == "super_admin")).ToArray())
            identity.RemoveClaim(claim);

        identity.AddClaim(new Claim("tenant_company_id", context.CompanyId.ToString()));
        if (context.CompanyRole is not null)
            identity.AddClaim(new Claim("tenant_role", context.CompanyRole));
        foreach (var permission in context.Permissions)
            identity.AddClaim(new Claim("tenant_permission", permission));
        if (context.IsSuperAdmin)
            identity.AddClaim(new Claim(ClaimTypes.Role, "super_admin"));
    }

    private static Guid? ReadSelector(HttpRequest request, out bool invalid)
    {
        invalid = false;
        var hasHeader = request.Headers.TryGetValue(CompanyHeader, out var values);
        if (!hasHeader && request.Path.StartsWithSegments("/hubs/leads"))
            values = request.Query["company_id"];
        if (values.Count == 0) return null;
        if (values.Count != 1 || !Guid.TryParse(values[0], out var companyId)
            || companyId == Guid.Empty)
        {
            invalid = true;
            return null;
        }
        return companyId;
    }

    private static (int Status, string Code, string Message) FailureResponse(
        TenantResolutionFailure failure) => failure switch
    {
        TenantResolutionFailure.InvalidIdentity =>
            (StatusCodes.Status401Unauthorized, "invalid_identity", "The authenticated identity is invalid."),
        TenantResolutionFailure.InactiveUser =>
            (StatusCodes.Status403Forbidden, "inactive_user", "This account is not active."),
        TenantResolutionFailure.CompanyRequired =>
            (StatusCodes.Status400BadRequest, "company_required", "Select one company for this request."),
        TenantResolutionFailure.CompanyInactive =>
            (StatusCodes.Status403Forbidden, "inactive_company", "The selected company is not active."),
        TenantResolutionFailure.MembershipInactive =>
            (StatusCodes.Status403Forbidden, "inactive_membership", "Your membership in the selected company is not active."),
        _ =>
            (StatusCodes.Status404NotFound, "company_not_found", "The selected company was not found.")
    };

    private static Task WriteProblemAsync(
        HttpContext context,
        int status,
        string code,
        string message)
    {
        context.Response.StatusCode = status;
        context.Response.ContentType = "application/problem+json";
        return context.Response.WriteAsync(JsonSerializer.Serialize(new
        {
            type = $"https://energycenterusa.com/problems/{code}",
            title = message,
            status,
            code
        }));
    }
}
