namespace Backend.Contracts;

public sealed record ControlHubDashboardResponse(
    IReadOnlyList<ControlHubAgencyResponse> Agencies,
    IReadOnlyList<ControlHubUserResponse> Users,
    IReadOnlyList<ControlHubMailboxResponse> Mailboxes,
    IReadOnlyList<ControlHubProviderResponse> Providers,
    IReadOnlyList<ControlHubActivityResponse> Activity,
    IReadOnlyList<ControlHubDomainHealthResponse> Domains);
public sealed record ControlHubAgencyResponse(Guid Id,string Name,string Slug,string Status,string Plan,int Users,int Mailboxes,int EmailsSent,int EmailLimit,int LeadsFound,int LeadLimit,string Health,string Theme);
public sealed record ControlHubUserResponse(Guid Id,Guid CompanyId,string Username,string Name,string Email,string Agency,string Role,string Status,bool MustChangePassword,int? DailyLeadLimit,DateTimeOffset? LastLogin,string[] Modules);
public sealed record ControlHubMailboxResponse(Guid Id,Guid CompanyId,string Email,string Agency,string Provider,string Health,string Status,int Sent,int Limit,DateTimeOffset? LastSync,string? ProviderStatus=null,string? WarmupStatus=null,int? DeliverabilityScore=null);
public sealed record ControlHubDomainHealthResponse(string Domain,string Health,string Status,string Spf,string Dkim,string Dmarc,int? DeliverabilityScore,DateTimeOffset CheckedAt,string[] Agencies);
public sealed record ControlHubProviderResponse(string Id,string Agency,string Discovery,string Ai,string Model,bool GoogleKey,bool AiKey,DateTimeOffset? LastChecked,string Health);
public sealed record ControlHubActivityResponse(long Id,DateTimeOffset Time,string Agency,string Actor,string Module,string Action,string Target,string Severity);
public sealed record CreateControlHubCompanyRequest(string Name,string? Slug,string Plan,int EmailLimit,int LeadLimit);
public sealed record UpdateControlHubCompanyRequest(string Name,string Slug,string Status,int EmailLimit,int LeadLimit,string Plan);
public sealed record CreateControlHubUserRequest(Guid CompanyId,string Email,string Username,string FullName,string Role,int? DailyLeadLimit,string[] Modules);
public sealed record UpdateControlHubUserRequest(Guid CompanyId,string Role,bool IsActive,int? DailyLeadLimit,string[] Modules);
public sealed record ControlHubTemporaryPasswordResponse(ControlHubDashboardResponse Dashboard,string TemporaryPassword);
public sealed record UpdateControlHubMailboxRequest(int DailySendingLimit,string Status);
public sealed record CreateControlHubMailboxRequest(
    Guid CompanyId,string EmailAddress,string SenderName,
    string ImapHost,int ImapPort,string ImapSecurity,string ImapUsername,string ImapPassword,
    string SmtpHost,int SmtpPort,string SmtpSecurity,bool UseImapCredentials,
    string? SmtpUsername,string? SmtpPassword,int DailySendingLimit);
public sealed record UpdateControlHubProviderRequest(string DiscoveryProvider,string IntentProvider,string? PrimaryModel,string? GooglePlacesApiKey,string? PrimaryApiKey);
