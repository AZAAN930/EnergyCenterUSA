using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using System.Net.Mail;
using System.Security.Cryptography;

namespace Backend.Controllers;

[ApiController,Route("api/control-hub"),Authorize(Roles="super_admin"),TenantNeutral]
public sealed class ControlHubController(ControlHubRepository repository,Backend.Services.MailboxConnectionTester mailboxTester):ControllerBase
{
  private static readonly HashSet<string> AllowedUserModules = new(StringComparer.Ordinal)
    {"website_leads","overview","prospects","campaigns","dnd","inbox","scraper","activity_logs","settings","settings_account","settings_users","settings_mailboxes","settings_background_services"};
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
  {
    var normalized=request with{Name=request.Name.Trim(),Slug=request.Slug.Trim().ToLowerInvariant(),Status=request.Status.Trim().ToLowerInvariant()};
    if(normalized.Name.Length is <2 or >200 || normalized.Slug.Length is <2 or >100 || normalized.Slug.Any(x=>!char.IsAsciiLetterOrDigit(x)&&x!='-') || normalized.Status is not("active" or "suspended") || normalized.EmailLimit<1||normalized.LeadLimit<1)return BadRequest(new{message="Enter a valid company, status, and positive limits."});
    try{return await repository.UpdateCompanyAsync(id,normalized,token)?Ok(await repository.DashboardAsync(token)):NotFound();}
    catch(Microsoft.Data.SqlClient.SqlException e)when(e.Number is 2601 or 2627){return Conflict(new{message="That company slug already exists."});}
  }

  [HttpDelete("companies/{id:guid}")]
  public async Task<IActionResult> ArchiveCompany(Guid id,CancellationToken token)=>
    await repository.ArchiveCompanyAsync(id,token)?Ok(await repository.DashboardAsync(token)):NotFound();

  [HttpPost("users")]
  public async Task<IActionResult> CreateUser(CreateControlHubUserRequest request,CancellationToken token)
  {if(!TryActor(out var actor))return Unauthorized();if(!ValidUser(request.Email,request.Username,request.FullName,request.Role,request.DailyLeadLimit)||!ValidModules(request.Role,request.Modules))return BadRequest(new{message="Enter a valid company, user identity, role, and permissions."});var password=TemporaryPassword();try{await repository.CreateUserAsync(request,password,actor,token);return Ok(new ControlHubTemporaryPasswordResponse(await repository.DashboardAsync(token),password));}catch(Microsoft.Data.SqlClient.SqlException e)when(e.Number is 2601 or 2627){return Conflict(new{message="That email or username already exists."});}}

  [HttpPatch("users/{id:guid}")]
  public async Task<IActionResult> UpdateUser(Guid id,UpdateControlHubUserRequest request,CancellationToken token)
  {if(!TryActor(out var actor))return Unauthorized();if(id==actor)return BadRequest(new{message="Manage your own Super Admin account from the main security settings."});if(request.Role is not("Admin" or "User")||request.DailyLeadLimit is <=0 or >100000||!ValidModules(request.Role,request.Modules))return BadRequest(new{message="Select a valid role and permissions."});return await repository.UpdateUserAsync(id,request,token)?Ok(await repository.DashboardAsync(token)):NotFound();}

  [HttpDelete("users/{id:guid}")]
  public async Task<IActionResult> ArchiveUser(Guid id,[FromQuery]Guid companyId,CancellationToken token){if(!TryActor(out var actor))return Unauthorized();if(id==actor)return BadRequest(new{message="You cannot suspend your own Super Admin account."});return await repository.ArchiveUserAsync(id,companyId,token)?Ok(await repository.DashboardAsync(token)):NotFound();}

  [HttpPost("users/{id:guid}/reset-password")]
  public async Task<IActionResult> ResetUserPassword(Guid id,CancellationToken token){if(!TryActor(out var actor))return Unauthorized();if(id==actor)return BadRequest(new{message="Use your account security settings to change your own password."});var password=TemporaryPassword();return await repository.ResetUserPasswordAsync(id,password,token)?Ok(new ControlHubTemporaryPasswordResponse(await repository.DashboardAsync(token),password)):NotFound();}

  [HttpPatch("mailboxes/{id:guid}")]
  public async Task<IActionResult> UpdateMailbox(Guid id,UpdateControlHubMailboxRequest request,CancellationToken token)
  {if(request.DailySendingLimit is <1 or >100000||request.Status is not("connected" or "disabled"))return BadRequest(new{message="Enter a valid limit and status."});try{return await repository.UpdateMailboxAsync(id,request,token)?Ok(await repository.DashboardAsync(token)):NotFound();}catch(Microsoft.Data.SqlClient.SqlException e)when(e.Number==51020){return Conflict(new{message=e.Message});}}

  [HttpPost("mailboxes")]
  public async Task<IActionResult> CreateMailbox(CreateControlHubMailboxRequest request,CancellationToken token)
  {if(!TryActor(out var actor))return Unauthorized();var connect=new ConnectConnectedMailboxRequest(request.EmailAddress,request.SenderName,request.ImapHost,request.ImapPort,request.ImapSecurity,request.ImapUsername,request.ImapPassword,request.SmtpHost,request.SmtpPort,request.SmtpSecurity,request.UseImapCredentials,request.SmtpUsername,request.SmtpPassword);var error=ConnectedMailboxesController.Validate(connect);if(error is not null||request.CompanyId==Guid.Empty||request.DailySendingLimit is <1 or >100000)return BadRequest(new{message=error??"Select a company and valid sending limit."});var smtpUser=request.UseImapCredentials?request.ImapUsername:request.SmtpUsername!;var smtpPassword=request.UseImapCredentials?request.ImapPassword:request.SmtpPassword!;try{await mailboxTester.TestAsync(new(Guid.Empty,request.EmailAddress.Trim(),request.SenderName.Trim(),request.ImapHost.Trim(),request.ImapPort,request.ImapSecurity,request.ImapUsername.Trim(),request.ImapPassword,request.SmtpHost.Trim(),request.SmtpPort,request.SmtpSecurity,smtpUser.Trim(),smtpPassword),token);await repository.CreateMailboxAsync(request,actor,token);return Ok(await repository.DashboardAsync(token));}catch(Microsoft.Data.SqlClient.SqlException e)when(e.Number is 51014 or 51015){return Conflict(new{message=e.Message});}catch(Microsoft.Data.SqlClient.SqlException e)when(e.Number is 2601 or 2627){return Conflict(new{message="That mailbox is being changed by another request. Refresh and try again."});}catch(MailKit.Security.AuthenticationException){return BadRequest(new{message="The mail server rejected the mailbox credentials."});}catch(OperationCanceledException)when(!token.IsCancellationRequested){return StatusCode(504,new{message="The mailbox connection test timed out."});}catch(Exception e)when(e is IOException or System.Net.Sockets.SocketException or MailKit.Security.SslHandshakeException){return BadRequest(new{message="The IMAP or SMTP server could not be reached securely."});}}

  [HttpDelete("mailboxes/{id:guid}")]
  public async Task<IActionResult> ArchiveMailbox(Guid id,CancellationToken token)
  {try{return await repository.ArchiveMailboxAsync(id,token)?Ok(await repository.DashboardAsync(token)):NotFound();}catch(Microsoft.Data.SqlClient.SqlException e)when(e.Number==51020){return Conflict(new{message=e.Message});}}
  [HttpDelete("mailboxes/{id:guid}/permanent")]
  public async Task<IActionResult> RemoveMailbox(Guid id,CancellationToken token)
  {try{return await repository.RemoveMailboxAsync(id,token)?Ok(await repository.DashboardAsync(token)):NotFound();}catch(Microsoft.Data.SqlClient.SqlException e)when(e.Number==547){return Conflict(new{message="This mailbox is referenced by campaign history. Disconnect it instead, or remove the related campaigns first."});}}

  [HttpPut("provider")]
  public async Task<IActionResult> UpdateProvider(UpdateControlHubProviderRequest request,CancellationToken token){if(!TryActor(out var actor))return Unauthorized();if(request.DiscoveryProvider is not("google_only" or "serper_google")||request.IntentProvider is not("groq" or "gemini" or "ollama"))return BadRequest(new{message="Select supported discovery and AI providers."});await repository.UpdateProviderAsync(request,actor,token);return Ok(await repository.DashboardAsync(token));}

  private bool TryActor(out Guid id)=>Guid.TryParse(User.FindFirstValue(ClaimTypes.NameIdentifier),out id);
  private static bool ValidUser(string email,string username,string name,string role,int? limit)=>MailAddress.TryCreate(email,out _)&&username.Length is >=3 and <=100&&name.Trim().Length is >=2 and <=200&&role is "Admin" or "User"&&limit is not(<=0 or >100000);
  private static bool ValidModules(string role,string[]? modules)=>modules is not null&&(role=="Admin"||modules.Length>0)&&modules.All(AllowedUserModules.Contains);
  private static string TemporaryPassword(){const string chars="ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%";var p=new char[16];p[0]='A';p[1]='a';p[2]='7';p[3]='!';for(var i=4;i<p.Length;i++)p[i]=chars[RandomNumberGenerator.GetInt32(chars.Length)];return new string(p.OrderBy(_=>RandomNumberGenerator.GetInt32(int.MaxValue)).ToArray());}
}
