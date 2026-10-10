using System.IdentityModel.Tokens.Jwt;
using Backend.Data;
using Backend.Security;
using Microsoft.Extensions.Configuration;

namespace Backend.Tests;

public sealed class JwtTokenServiceTests
{
    [Fact]
    public void Access_tokens_have_a_short_required_expiration()
    {
        var configuration=new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Jwt:Key"]="test-signing-key-that-is-longer-than-thirty-two-bytes",
            ["Jwt:Issuer"]="tests",
            ["Jwt:Audience"]="tests-client",
            ["Jwt:ExpiryMinutes"]="15"
        }).Build();
        var user=new AuthUser(Guid.NewGuid(),"user@example.test","user","Test User",["user"],[],false);
        var sessionId=Guid.NewGuid();

        var result=new JwtTokenService(configuration).CreateAccessToken(user,sessionId);
        var token=new JwtSecurityTokenHandler().ReadJwtToken(result.Value);

        Assert.NotNull(token.Payload.Expiration);
        Assert.Equal(sessionId.ToString(),token.Claims.Single(claim=>claim.Type==JwtTokenService.SessionIdClaim).Value);
        Assert.InRange(result.ExpiresAt,DateTimeOffset.UtcNow.AddMinutes(14),DateTimeOffset.UtcNow.AddMinutes(16));
    }
}
