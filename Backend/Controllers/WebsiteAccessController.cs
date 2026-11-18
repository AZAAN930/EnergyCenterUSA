using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController,Route("api/control-hub/website-leads"),Authorize(Roles="super_admin"),TenantNeutral]
public sealed class WebsiteAccessController(WebsiteLeadsRepository repository):ControllerBase
{
    [HttpGet]
    public async Task<IActionResult> List(CancellationToken token)=>Ok(await repository.AccessList(token));
    [HttpPut("{company:guid}")]
    public async Task<IActionResult> Update(Guid company,WebsiteAccessRequest request,CancellationToken token)
    {
        if(!Guid.TryParse(User.FindFirstValue(ClaimTypes.NameIdentifier),out var actor))return Unauthorized();
        try{return Ok(await repository.SetAccess(company,request.Enabled,actor,token));}
        catch(Microsoft.Data.SqlClient.SqlException e) when(e.Number==51000){return NotFound();}
    }
}
