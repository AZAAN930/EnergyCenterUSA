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

        var (token, expiresAt) = tokens.Create(user);
        return Ok(new LoginResponse(token, expiresAt, ToResponse(user)));
    }

    [HttpGet("me")]
    [Authorize]
    public ActionResult<UserResponse> Me()
    {
        var idValue = User.FindFirstValue(JwtRegisteredClaimNames.Sub)
            ?? User.FindFirstValue(ClaimTypes.NameIdentifier);
        if (!Guid.TryParse(idValue, out var id)) return Unauthorized();

        return Ok(new UserResponse(
            id,
            User.FindFirstValue(JwtRegisteredClaimNames.Email) ?? User.FindFirstValue(ClaimTypes.Email) ?? string.Empty,
            User.FindFirstValue("username") ?? string.Empty,
            User.FindFirstValue("name") ?? User.FindFirstValue(ClaimTypes.Name) ?? string.Empty,
            User.FindAll(ClaimTypes.Role).Select(claim => claim.Value).ToArray(),
            string.Equals(User.FindFirstValue("must_change_password"), "true", StringComparison.OrdinalIgnoreCase)));
    }

    private static UserResponse ToResponse(AuthUser user) =>
        new(user.Id, user.Email, user.Username, user.FullName, user.Roles, user.MustChangePassword);
}
