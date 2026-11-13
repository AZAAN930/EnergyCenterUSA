using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.SignalR;

namespace Backend.Hubs;

[Authorize(Policy = "leadpulse")]
public sealed class LeadPulseHub : Hub<ILeadPulseClient>
{
    public static string ProspectsGroup(Guid companyId) => $"company:{companyId:D}:module:prospects";
    public static string LiveFeedGroup(Guid companyId) => $"company:{companyId:D}:module:live_feed";
    public static string UserGroup(Guid companyId,Guid userId) => $"company:{companyId:D}:user:{userId:D}";
    public static string InboxGroup(Guid companyId) => $"company:{companyId:D}:module:inbox";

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
        if (!Guid.TryParse(user.FindFirstValue("tenant_company_id"),out var companyId))
        {
            Context.Abort();
            return;
        }

        await Groups.AddToGroupAsync(Context.ConnectionId, UserGroup(companyId,userId));

        if(user.IsInRole("super_admin") || (user.HasClaim("module","inbox") && user.HasClaim("tenant_permission","lead_search.jobs.read")))
            await Groups.AddToGroupAsync(Context.ConnectionId,InboxGroup(companyId));

        var companyWide = user.IsInRole("super_admin")
            || user.HasClaim("tenant_role", "company_admin")
            || user.HasClaim("tenant_role", "manager");
        if (companyWide && user.HasClaim("tenant_permission", "prospects.read"))
            await Groups.AddToGroupAsync(Context.ConnectionId, ProspectsGroup(companyId));
        if (companyWide && user.HasClaim("tenant_permission", "live_feed.read"))
            await Groups.AddToGroupAsync(Context.ConnectionId, LiveFeedGroup(companyId));

        await base.OnConnectedAsync();
    }
}
