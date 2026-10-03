using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using System.Security.Claims;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Route("api/tenant")]
[Authorize(Policy = "active-session")]
public sealed class TenantContextController(
    ITenantContextAccessor tenantAccessor,
    TenantAdministrationRepository? administrationRepository = null) : ControllerBase
{
  [HttpGet("companies")]
  [TenantNeutral]
  public async Task<ActionResult<IReadOnlyList<TenantCompanyOptionResponse>>> GetCompanies(
      CancellationToken cancellationToken)
  {
    if (!Guid.TryParse(User.FindFirstValue(ClaimTypes.NameIdentifier), out var userId))
      return Unauthorized();
    return Ok(await (administrationRepository
        ?? throw new InvalidOperationException("Tenant administration is not configured."))
        .GetAvailableCompaniesAsync(userId, cancellationToken));
  }

  [HttpGet("context")]
  public ActionResult<TenantContextResponse> Get()
  {
    var tenant = tenantAccessor.RequireCurrent();
    var permissions = tenant.Permissions.Order(StringComparer.Ordinal).ToArray();
    return Ok(new TenantContextResponse(
        tenant.CompanyId, tenant.CompanyName, tenant.CompanySlug, tenant.UserId,
        tenant.IsSuperAdmin, tenant.CompanyRole, permissions, Modules(permissions)));
  }

  private static string[] Modules(IReadOnlyCollection<string> permissions)
  {
    var mapping = new Dictionary<string, string>
    {
      ["live_feed"] = "live_feed.read",
      ["prospects"] = "prospects.read",
      ["offers"] = "offers.read",
      ["offer_approvals"] = "offers.approve",
      ["scraper"] = "lead_search.jobs.read",
      ["activity_logs"] = "activity_logs.read",
      ["settings"] = "company.settings.read"
    };
    return mapping.Where(pair => permissions.Contains(pair.Value)).Select(pair => pair.Key).ToArray();
  }
}
