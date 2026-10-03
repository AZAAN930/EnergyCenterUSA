using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;

namespace Backend.Controllers;

[ApiController]
[Route("api/auth")]
public sealed class AuthController(AuthRepository repository, JwtTokenService tokens) : ControllerBase
{
    [HttpPost("login")]
    [AllowAnonymous]
    [EnableRateLimiting("login")]
    public async Task<ActionResult<LoginResponse>> Login(LoginRequest request, CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(request.Identifier) || string.IsNullOrEmpty(request.Password))
            return BadRequest(new { message = "Username/email and password are required." });

        var user = await repository.VerifyCredentialsAsync(request.Identifier, request.Password, cancellationToken);
        if (user is null) return Unauthorized(new { message = "Invalid username/email or password." });

        var token = tokens.Create(user);
        return Ok(new LoginResponse(token, null, ToResponse(user)));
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
            modules = ["live_feed", "prospects", "scraper", "activity_logs", "settings"];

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

        var token = tokens.Create(user);
        return Ok(new LoginResponse(token, null, ToResponse(user)));
    }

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
