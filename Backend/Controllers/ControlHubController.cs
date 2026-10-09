using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController,Route("api/control-hub"),Authorize(Roles="super_admin"),TenantNeutral]
public sealed class ControlHubController(ControlHubRepository repository):ControllerBase
{
  [HttpGet("dashboard")]
  public async Task<ActionResult<ControlHubDashboardResponse>> Dashboard(CancellationToken token)=>Ok(await repository.DashboardAsync(token));

  [HttpPost("companies")]
  public async Task<IActionResult> CreateCompany(CreateControlHubCompanyRequest request,CancellationToken token)
  {
    if(!Guid.TryParse(User.FindFirstValue(ClaimTypes.NameIdentifier),out var actor))return Unauthorized();
    var name=request.Name.Trim();var slug=(request.Slug??"").Trim().ToLowerInvariant();if(slug.Length==0)slug=string.Join('-',name.ToLowerInvariant().Split(' ',StringSplitOptions.RemoveEmptyEntries));
    if(name.Length is <2 or >200 || slug.Length is <2 or >100 || slug.Any(x=>!char.IsAsciiLetterOrDigit(x)&&x!='-') || request.EmailLimit<1 || request.LeadLimit<1)return BadRequest(new{message="Enter a valid company and positive limits."});
    try{await repository.CreateCompanyAsync(request with{Name=name,Slug=slug},actor,token);return Ok(await repository.DashboardAsync(token));}
    catch(Microsoft.Data.SqlClient.SqlException e)when(e.Number is 2601 or 2627){return Conflict(new{message="That company slug already exists."});}
  }

  [HttpPatch("companies/{id:guid}")]
  public async Task<IActionResult> UpdateCompany(Guid id,UpdateControlHubCompanyRequest request,CancellationToken token)
  {if(request.EmailLimit<1||request.LeadLimit<1)return BadRequest(new{message="Limits must be positive."});return await repository.UpdateCompanyAsync(id,request,token)?Ok(await repository.DashboardAsync(token)):NotFound();}
}
