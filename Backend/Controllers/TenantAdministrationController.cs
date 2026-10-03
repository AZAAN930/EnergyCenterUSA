using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;

namespace Backend.Controllers;

[ApiController]
[Route("api/admin/companies")]
[Authorize(Roles = "super_admin")]
[TenantNeutral]
public sealed class TenantAdministrationController(TenantAdministrationRepository repository)
    : ControllerBase
{
  [HttpGet]
  public async Task<ActionResult<IReadOnlyList<CompanySummaryResponse>>> GetAll(
      CancellationToken token) => Ok(await repository.GetCompaniesAsync(token));

  [HttpGet("{id:guid}")]
  public async Task<ActionResult<CompanySummaryResponse>> Get(Guid id, CancellationToken token)
  {
    var company = await repository.GetCompanyAsync(id, token);
    return company is null ? NotFound() : Ok(company);
  }

  [HttpPost]
  public async Task<ActionResult<CompanySummaryResponse>> Create(
      CreateCompanyRequest request,
      CancellationToken token)
  {
    if (!TryUserId(out var actor)) return Unauthorized();
    var name = request.Name.Trim();
    var slug = request.Slug.Trim().ToLowerInvariant();
    if (name.Length is < 2 or > 200 || slug.Length is < 2 or > 100
        || slug.Any(character => !(char.IsAsciiLetterOrDigit(character) || character == '-')))
      return BadRequest(new { message = "Enter a valid company name and lowercase URL slug." });
    try
    {
      var company = await repository.CreateCompanyAsync(new(name, slug), actor, token);
      return CreatedAtAction(nameof(Get), new { id = company.Id }, company);
    }
    catch (SqlException exception) when (exception.Number is 2601 or 2627)
    {
      return Conflict(new { message = "A company with this name or slug already exists." });
    }
  }

  [HttpPatch("{id:guid}")]
  public async Task<ActionResult<CompanySummaryResponse>> Update(
      Guid id,
      UpdateCompanyRequest request,
      CancellationToken token)
  {
    var status = request.Status.Trim().ToLowerInvariant();
    if (status is not ("active" or "suspended"))
      return BadRequest(new { message = "Company status must be active or suspended." });
    var company = await repository.UpdateCompanyAsync(id, status, token);
    return company is null ? NotFound() : Ok(company);
  }

  [HttpPost("{id:guid}/enter")]
  public async Task<ActionResult<CompanySummaryResponse>> Enter(Guid id, CancellationToken token)
  {
    if (!TryUserId(out var actor)) return Unauthorized();
    var company = await repository.GetCompanyAsync(id, token);
    if (company is null) return NotFound();
    if (company.Status != "active")
      return Conflict(new { message = "Suspended companies cannot be entered." });
    await repository.AuditContextEntryAsync(
        id, actor, HttpContext.Connection.RemoteIpAddress?.ToString(),
        Request.Headers.UserAgent.ToString(), token);
    return Ok(company);
  }

  private bool TryUserId(out Guid userId) => Guid.TryParse(
      User.FindFirstValue(ClaimTypes.NameIdentifier), out userId);
}
