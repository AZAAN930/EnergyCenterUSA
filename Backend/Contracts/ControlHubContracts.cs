namespace Backend.Contracts;

public sealed record ControlHubDashboardResponse(
    IReadOnlyList<ControlHubAgencyResponse> Agencies,
    IReadOnlyList<ControlHubUserResponse> Users,
    IReadOnlyList<ControlHubMailboxResponse> Mailboxes,
    IReadOnlyList<ControlHubProviderResponse> Providers,
    IReadOnlyList<ControlHubActivityResponse> Activity);
public sealed record ControlHubAgencyResponse(Guid Id,string Name,string Slug,string Status,string Plan,int Users,int Mailboxes,int EmailsSent,int EmailLimit,int LeadsFound,int LeadLimit,string Health,string Theme);
public sealed record ControlHubUserResponse(Guid Id,string Name,string Email,string Agency,string Role,string Status,DateTimeOffset? LastLogin);
public sealed record ControlHubMailboxResponse(Guid Id,string Email,string Agency,string Provider,string Health,int Sent,int Limit,DateTimeOffset? LastSync);
public sealed record ControlHubProviderResponse(string Id,string Agency,string Discovery,string Ai,string Model,bool GoogleKey,bool AiKey,DateTimeOffset? LastChecked,string Health);
public sealed record ControlHubActivityResponse(long Id,DateTimeOffset Time,string Agency,string Actor,string Action,string Target,string Severity);
public sealed record CreateControlHubCompanyRequest(string Name,string? Slug,string Plan,int EmailLimit,int LeadLimit);
public sealed record UpdateControlHubCompanyRequest(string Name,string Slug,string Status,int EmailLimit,int LeadLimit,string Plan);
