using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.Filters;
using Microsoft.Data.SqlClient;

namespace Backend.Controllers;

[ApiController,Route("api/website-leads"),Authorize(Policy="active-session")]
public sealed class WebsiteLeadsController(WebsiteLeadsRepository repository,ITenantContextAccessor tenants):ControllerBase,IAsyncActionFilter,IExceptionFilter
{
    private TenantContext Tenant=>tenants.RequireCurrent();
    private bool Manage=>Tenant.HasPermission("website_leads.manage");
    [NonAction]
    public async Task OnActionExecutionAsync(ActionExecutingContext context,ActionExecutionDelegate next)
    {
        var permitted=Tenant.IsSuperAdmin||Tenant.CompanyRole=="company_admin"||Tenant.HasPermission("website_leads.read");
        var enabled=permitted&&await repository.Enabled(Tenant.CompanyId,HttpContext.RequestAborted);
        if(context.ActionDescriptor.RouteValues["action"]==nameof(Capability))
        {context.Result=Ok(new {enabled,canManage=enabled&&Manage});return;}
        if(!enabled){context.Result=Forbid();return;}
        try{await next();}
        catch(SqlException e) when(e.Number is 51000 or 51001 or 2601 or 2627)
        {context.Result=Conflict(new{message=e.Number is 2601 or 2627?"That website or resource already exists.":e.Message});}
    }
    [NonAction]
    public void OnException(ExceptionContext context)
    {
        if(context.Exception is SqlException e && e.Number is 51000 or 51001 or 2601 or 2627)
        {context.Result=Conflict(new{message=e.Number is 2601 or 2627?"That website or resource already exists.":e.Message});context.ExceptionHandled=true;}
    }
    [HttpGet("capability")]
    public IActionResult Capability()=>Ok();
    [HttpGet("setup")]
    public async Task<IActionResult> Setup(CancellationToken token)=>Manage?Ok((await repository.Setup(Tenant.CompanyId,token))[0]):Forbid();
    [HttpPut("sites/{id:long}")]
    public async Task<IActionResult> SaveSite(long id,WebsiteSiteRequest r,CancellationToken token)
    {
        if(!Manage)return Forbid();
        if(id<0||string.IsNullOrWhiteSpace(r.Name)||r.Name.Length>200||!WebsiteLeadValidation.HttpsUrl(r.Origin,true)||r.MailboxId==Guid.Empty)return BadRequest(new{message="Enter a website name, its HTTPS origin without a trailing slash, and a connected account."});
        return Ok(await repository.SaveSite(Tenant.CompanyId,id,r,Tenant.UserId,token));
    }
    [HttpPut("resources/{id:long}")]
    public async Task<IActionResult> SaveResource(long id,WebsiteResourceRequest r,CancellationToken token)
    {
        if(!Manage)return Forbid();
        if(id<0||r.SiteId<=0||!WebsiteLeadValidation.Code(r.Code)||string.IsNullOrWhiteSpace(r.Title)||r.Title.Length>200||!WebsiteLeadValidation.HttpsUrl(r.DownloadUrl)||string.IsNullOrWhiteSpace(r.Subject)||r.Subject.Length>200||r.Subject.Any(char.IsControl)||string.IsNullOrWhiteSpace(r.Body)||r.Body.Length>8000)
            return BadRequest(new{message="Enter a resource code, title, HTTPS download link, subject and message (up to 8,000 characters)."});
        return Ok(await repository.SaveResource(Tenant.CompanyId,id,r,Tenant.UserId,token));
    }
    [HttpGet("sites/{id:long}/keys")]
    public async Task<IActionResult> Keys(long id,CancellationToken token)=>Manage?Ok(await repository.Keys(Tenant.CompanyId,id,token)):Forbid();
    [HttpPost("sites/{id:long}/key")]
    public async Task<IActionResult> RotateKey(long id,CancellationToken token)=>Manage?Ok(new{key=await repository.RotateKey(Tenant.CompanyId,id,Tenant.UserId,token)}):Forbid();
    [HttpDelete("sites/{id:long}/key")]
    public async Task<IActionResult> RevokeKey(long id,CancellationToken token)=>Manage?Ok(await repository.RevokeKey(Tenant.CompanyId,id,Tenant.UserId,token)):Forbid();
    [HttpGet("requests")]
    public async Task<IActionResult> Leads(CancellationToken token,[FromQuery]int page=1,[FromQuery]string search="",[FromQuery]string status="")
    {
        if(page<1||page>100000||search.Length>254||status.Length>24)return BadRequest();
        return Ok((await repository.Leads(Tenant.CompanyId,page,search.Trim(),status,token))[0]);
    }
    [HttpGet("requests/{id:long}/attempts")]
    public async Task<IActionResult> Attempts(long id,CancellationToken token)=>Ok(await repository.Attempts(Tenant.CompanyId,id,token));
    [HttpPost("requests/{id:long}/retry")]
    public async Task<IActionResult> Retry(long id,WebsiteRetryRequest r,CancellationToken token)=>Manage?Ok(await repository.Retry(Tenant.CompanyId,id,r,Tenant.UserId,token)):Forbid();
    [HttpPost("requests/{id:long}/resolve")]
    public async Task<IActionResult> Resolve(long id,WebsiteResolveRequest r,CancellationToken token)=>Manage?Ok(await repository.Resolve(Tenant.CompanyId,id,r,Tenant.UserId,token)):Forbid();
}

[ApiController,Route("api/website-resources"),AllowAnonymous,TenantNeutral,RequestSizeLimit(4096)]
public sealed class WebsiteResourceIntakeController(WebsiteLeadsRepository repository):ControllerBase
{
    [HttpGet("capability")]
    public async Task<IActionResult> Capability(CancellationToken token)
    {
        var identity=await repository.Authenticate(Request.Headers["X-Website-Key"].ToString(),Request.Headers["X-Website-Origin"].ToString(),token);
        return Ok(new{available=identity is not null});
    }
    [HttpPost("requests")]
    public async Task<IActionResult> Intake(WebsiteIntakeRequest r,CancellationToken token)
    {
        if(!WebsiteLeadValidation.Intake(r))return BadRequest(new{message="Please check your email and try again."});
        var identity=await repository.Authenticate(Request.Headers["X-Website-Key"].ToString(),Request.Headers["X-Website-Origin"].ToString(),token);
        if(identity is null)return Unauthorized(new{message="Resource requests are unavailable."});
        try
        {
            var result=await repository.Intake(identity.Value.Company,identity.Value.Site,r,token);
            return Accepted(new{accepted=result[0].GetProperty("accepted").GetBoolean()});
        }
        catch(SqlException e) when(e.Number is 51000 or 51001 or 51002)
        {return StatusCode(e.Number==51002?429:409,new{message=e.Number==51002?"Please wait before requesting again.":"The resource request could not be accepted. Please try again later."});}
    }
}
