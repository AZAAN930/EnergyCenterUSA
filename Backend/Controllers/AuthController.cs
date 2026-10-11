using System.IdentityModel.Tokens.Jwt;
using System.Security.Cryptography;
using System.Security.Claims;
using System.Text;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;

namespace Backend.Controllers;

[ApiController]
[ResponseCache(NoStore = true, Location = ResponseCacheLocation.None)]
[Route("api/auth")]
public sealed class AuthController(AuthRepository repository, AuthSessionRepository sessions, JwtTokenService tokens, IConfiguration configuration) : ControllerBase
{
    private const string RefreshCookie = "ecusa_refresh";
    [HttpPost("login")]
    [AllowAnonymous]
    [EnableRateLimiting("login")]
    public async Task<ActionResult<LoginResponse>> Login(LoginRequest request, CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.Identifier) || string.IsNullOrEmpty(request.Password))
            return BadRequest(new { message = "Username/email and password are required." });

        var user = await repository.VerifyCredentialsAsync(request.Identifier, request.Password, cancellationToken);
        if (user is null) return Unauthorized(new { message = "Invalid username/email or password." });

        return Ok(await CreateSessionResponseAsync(user,cancellationToken));
    }

    [HttpPost("worker-login")]
    [AllowAnonymous]
    [EnableRateLimiting("session-refresh")]
    public async Task<ActionResult<LoginResponse>> WorkerLogin(
        LoginRequest request,
        [FromHeader(Name = "X-Worker-Key")] string? workerKey,
        CancellationToken cancellationToken)
    {
        if (!ValidWorkerKey(workerKey))
            return Unauthorized(new { message = "Worker authentication failed." });
        if (string.IsNullOrWhiteSpace(request.Identifier) || string.IsNullOrEmpty(request.Password))
            return BadRequest(new { message = "Worker identifier and password are required." });
        var user = await repository.VerifyCredentialsAsync(request.Identifier, request.Password, cancellationToken);
        if (user is null) return Unauthorized(new { message = "Worker authentication failed." });
        return Ok(await CreateSessionResponseAsync(user,cancellationToken,worker:true));
    }

    [HttpPost("refresh")]
    [AllowAnonymous]
    [EnableRateLimiting("session-refresh")]
    public async Task<ActionResult<LoginResponse>> Refresh(CancellationToken cancellationToken)
    {
        var rotated=await sessions.RotateAsync(Request.Cookies[RefreshCookie],cancellationToken);
        if(rotated is null){DeleteRefreshCookie();return Unauthorized(new{message="Your session is no longer active. Please sign in again."});}
        SetRefreshCookie(rotated.Token,rotated.ExpiresAt);
        var access=tokens.CreateAccessToken(rotated.User,rotated.SessionId);
        return Ok(new LoginResponse(access.Value,access.ExpiresAt,ToResponse(rotated.User)));
    }

    [HttpPost("logout")]
    [AllowAnonymous]
    public async Task<IActionResult> Logout(CancellationToken cancellationToken)
    {
        await sessions.RevokeAsync(Request.Cookies[RefreshCookie],cancellationToken);
        DeleteRefreshCookie();
        return NoContent();
    }

    [HttpGet("me")]
    [Authorize]
    [TenantNeutral]
    public ActionResult<UserResponse> Me()
    {
        var idValue = User.FindFirstValue(JwtRegisteredClaimNames.Sub)
            ?? User.FindFirstValue(ClaimTypes.NameIdentifier);
        if (!Guid.TryParse(idValue, out var id)) return Unauthorized();

        var roles = User.FindAll(ClaimTypes.Role).Select(claim => claim.Value).ToArray();
        var modules = User.FindAll("module").Select(claim => claim.Value).ToArray();
        if (modules.Length == 0 && roles.Contains("super_admin"))
            modules = ["live_feed", "prospects", "dnd", "scraper", "activity_logs", "settings"];

        return Ok(new UserResponse(
            id,
            User.FindFirstValue(JwtRegisteredClaimNames.Email) ?? User.FindFirstValue(ClaimTypes.Email) ?? string.Empty,
            User.FindFirstValue("username") ?? string.Empty,
            User.FindFirstValue("name") ?? User.FindFirstValue(ClaimTypes.Name) ?? string.Empty,
            roles,
            modules,
            string.Equals(User.FindFirstValue("must_change_password"), "true", StringComparison.OrdinalIgnoreCase)));
    }

    [HttpPost("change-password")]
    [Authorize]
    [TenantNeutral]
    [ProducesResponseType<LoginResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status400BadRequest)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    public async Task<ActionResult<LoginResponse>> ChangePassword(
        ChangePasswordRequest request,
        CancellationToken cancellationToken)
    {
        var idValue = User.FindFirstValue(JwtRegisteredClaimNames.Sub)
            ?? User.FindFirstValue(ClaimTypes.NameIdentifier);
        if (!Guid.TryParse(idValue, out var userId)) return Unauthorized();
        if (string.IsNullOrEmpty(request.CurrentPassword))
            return BadRequest(new { message = "Current password is required." });
        if (!IsStrongPassword(request.NewPassword))
        {
            return BadRequest(new
            {
                message = "New password must be 12-128 characters with uppercase, lowercase, number, and symbol."
            });
        }
        if (request.CurrentPassword == request.NewPassword)
            return BadRequest(new { message = "New password must be different from the current password." });

        var user = await repository.ChangePasswordAsync(
            userId,
            request.CurrentPassword,
            request.NewPassword,
            cancellationToken);
        if (user is null) return BadRequest(new { message = "Current password is incorrect." });

        await sessions.RevokeAllAsync(userId,cancellationToken);
        return Ok(await CreateSessionResponseAsync(user,cancellationToken));
    }

    [HttpPost("complete-temporary-password")]
    [Authorize]
    [TenantNeutral]
    [EnableRateLimiting("password-setup")]
    public async Task<ActionResult<LoginResponse>> CompleteTemporaryPassword(
        CompleteTemporaryPasswordRequest request,CancellationToken cancellationToken)
    {
        if(!string.Equals(User.FindFirstValue("must_change_password"),"true",StringComparison.OrdinalIgnoreCase))
            return Conflict(new{message="This account does not require a temporary password change."});
        var idValue=User.FindFirstValue(JwtRegisteredClaimNames.Sub)??User.FindFirstValue(ClaimTypes.NameIdentifier);
        if(!Guid.TryParse(idValue,out var userId))return Unauthorized();
        if(!IsStrongPassword(request.NewPassword))return BadRequest(new{message="New password must be 12-128 characters with uppercase, lowercase, number, and symbol."});
        var user=await repository.CompleteTemporaryPasswordAsync(userId,request.NewPassword,cancellationToken);
        if(user is null)return BadRequest(new{message="Choose a password different from your temporary password."});
        await sessions.RevokeAllAsync(userId,cancellationToken);
        return Ok(await CreateSessionResponseAsync(user,cancellationToken));
    }

    private async Task<LoginResponse> CreateSessionResponseAsync(AuthUser user,CancellationToken cancellationToken,bool worker=false)
    {
        var refresh=await sessions.CreateAsync(user,cancellationToken,worker);
        if(!worker)SetRefreshCookie(refresh.Token,refresh.ExpiresAt);
        var access=tokens.CreateAccessToken(user,refresh.SessionId);
        return new(access.Value,access.ExpiresAt,ToResponse(user));
    }

    private bool ValidWorkerKey(string? provided)
    {
        var configured=configuration["WorkerAuth:Key"];
        if(string.IsNullOrWhiteSpace(configured)||string.IsNullOrWhiteSpace(provided))return false;
        var expected=SHA256.HashData(Encoding.UTF8.GetBytes(configured));
        var actual=SHA256.HashData(Encoding.UTF8.GetBytes(provided));
        return CryptographicOperations.FixedTimeEquals(expected,actual);
    }

    private void SetRefreshCookie(string value,DateTimeOffset expiresAt)=>Response.Cookies.Append(
        RefreshCookie,value,new CookieOptions{HttpOnly=true,Secure=Request.IsHttps,SameSite=SameSiteMode.Strict,Path="/api/auth",Expires=expiresAt});

    private void DeleteRefreshCookie()=>Response.Cookies.Delete(
        RefreshCookie,new CookieOptions{HttpOnly=true,Secure=Request.IsHttps,SameSite=SameSiteMode.Strict,Path="/api/auth"});

    private static bool IsStrongPassword(string? password) =>
        password is { Length: >= 12 and <= 128 }
        && password.Any(char.IsUpper)
        && password.Any(char.IsLower)
        && password.Any(char.IsDigit)
        && password.Any(character => !char.IsLetterOrDigit(character));

    private static UserResponse ToResponse(AuthUser user) =>
        new(
            user.Id,
            user.Email,
            user.Username,
            user.FullName,
            user.Roles,
            user.Modules,
            user.MustChangePassword);
}
