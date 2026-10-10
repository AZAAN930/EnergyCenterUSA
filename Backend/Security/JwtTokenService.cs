using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text;
using Backend.Data;
using Microsoft.IdentityModel.Tokens;

namespace Backend.Security;

public sealed class JwtTokenService(IConfiguration configuration)
{
    public const string SessionIdClaim = "session_id";
    public sealed record AccessToken(string Value, DateTimeOffset ExpiresAt);

    public string Create(AuthUser user,Guid sessionId) => CreateAccessToken(user,sessionId).Value;

    public AccessToken CreateAccessToken(AuthUser user,Guid sessionId)
    {
        var expiresAt = DateTimeOffset.UtcNow.AddMinutes(
            Math.Clamp(configuration.GetValue<int?>("Jwt:ExpiryMinutes") ?? 15, 5, 15));
        var claims = new List<Claim>
        {
            new(JwtRegisteredClaimNames.Sub, user.Id.ToString()),
            new(JwtRegisteredClaimNames.Jti, Guid.NewGuid().ToString("N")),
            new(JwtRegisteredClaimNames.Email, user.Email),
            new(SessionIdClaim, sessionId.ToString()),
            new("username", user.Username),
            new("name", user.FullName),
            new("must_change_password", user.MustChangePassword.ToString().ToLowerInvariant())
        };
        claims.AddRange(user.Roles.Select(role => new Claim(ClaimTypes.Role, role)));
        claims.AddRange(user.Modules.Select(module => new Claim("module", module)));

        var credentials = new SigningCredentials(
            new SymmetricSecurityKey(Encoding.UTF8.GetBytes(configuration["Jwt:Key"]!)),
            SecurityAlgorithms.HmacSha256);
        var token = new JwtSecurityToken(
            configuration["Jwt:Issuer"],
            configuration["Jwt:Audience"],
            claims,
            expires: expiresAt.UtcDateTime,
            signingCredentials: credentials);
        return new(new JwtSecurityTokenHandler().WriteToken(token), expiresAt);
    }
}
