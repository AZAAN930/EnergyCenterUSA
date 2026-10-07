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
    TenantAdministrationRepository? administrationRepository = null,
    AgencySettingsRepository? agencySettingsRepository = null) : ControllerBase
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
    var modules = User.FindAll("module")
        .Select(claim => claim.Value)
        .Distinct(StringComparer.Ordinal)
        .Order(StringComparer.Ordinal)
        .ToArray();
    return Ok(new TenantContextResponse(
        tenant.CompanyId, tenant.CompanyName, tenant.CompanySlug, tenant.UserId,
        tenant.IsSuperAdmin, tenant.CompanyRole, permissions, modules,
        tenant.LogoDataUrl, tenant.Theme));
  }

  [HttpPut("agency-settings")]
  [Authorize(Policy = "settings:account")]
  public async Task<ActionResult<AgencySettingsResponse>> UpdateAgencySettings(
      UpdateAgencySettingsRequest request, CancellationToken cancellationToken)
  {
    var name = request.Name?.Trim();
    var theme = request.Theme?.Trim().ToLowerInvariant();
    if (string.IsNullOrWhiteSpace(name) || name.Length > 200)
      return BadRequest(new { message = "Agency name is required and cannot exceed 200 characters." });
    string[] themes = ["emerald", "ocean", "royal", "violet", "rose", "sunset", "amber", "slate", "teal", "crimson"];
    if (!themes.Contains(theme, StringComparer.Ordinal))
      return BadRequest(new { message = "Choose a valid dashboard color theme." });
    if (request.LogoDataUrl is { Length: > 1400000 } ||
        request.LogoDataUrl is not null && !request.LogoDataUrl.StartsWith("data:image/", StringComparison.OrdinalIgnoreCase))
      return BadRequest(new { message = "Upload a valid image no larger than 1 MB." });
    return Ok(await (agencySettingsRepository ?? throw new InvalidOperationException("Agency settings are unavailable."))
        .UpdateAsync(name, request.LogoDataUrl, theme!, cancellationToken));
  }
}
