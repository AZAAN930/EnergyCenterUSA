using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.SignalR;

namespace Backend.Hubs;

[Authorize(Policy = "leadpulse")]
public sealed class LeadPulseHub : Hub<ILeadPulseClient>
{
    public const string ProspectsGroup = "module:prospects";
    public const string LiveFeedGroup = "module:live_feed";
    public static string UserGroup(Guid userId) => $"user:{userId:D}";

    public override async Task OnConnectedAsync()
    {
        var user = Context.User;
        if (user?.Identity?.IsAuthenticated != true)
        {
            Context.Abort();
            return;
        }

        var idValue = user.FindFirstValue(JwtRegisteredClaimNames.Sub)
            ?? user.FindFirstValue(ClaimTypes.NameIdentifier);
        if (!Guid.TryParse(idValue, out var userId))
        {
            Context.Abort();
            return;
        }

        await Groups.AddToGroupAsync(Context.ConnectionId, UserGroup(userId));

        if (user.IsInRole("super_admin") || user.HasClaim("module", "prospects"))
            await Groups.AddToGroupAsync(Context.ConnectionId, ProspectsGroup);
        if (user.IsInRole("super_admin") || user.HasClaim("module", "live_feed"))
            await Groups.AddToGroupAsync(Context.ConnectionId, LiveFeedGroup);

        await base.OnConnectedAsync();
    }
}
