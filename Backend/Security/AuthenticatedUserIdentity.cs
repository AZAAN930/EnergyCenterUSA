using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;

namespace Backend.Security;

internal static class AuthenticatedUserIdentity
{
    public static bool TryGetUserId(ClaimsPrincipal user, out Guid userId)
    {
        userId = default;
        if (user.Identity?.IsAuthenticated != true)
            return false;

        var identityClaims = user.Claims
            .Where(claim => claim.Type is JwtRegisteredClaimNames.Sub
                or ClaimTypes.NameIdentifier)
            .ToArray();
        return identityClaims.Length == 1
            && Guid.TryParse(identityClaims[0].Value, out userId);
    }
}
