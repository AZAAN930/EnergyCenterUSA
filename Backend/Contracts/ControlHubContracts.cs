namespace Backend.Contracts;

public sealed record ControlHubDashboardResponse(
    IReadOnlyList<ControlHubAgencyResponse> Agencies,
    IReadOnlyList<ControlHubUserResponse> Users,
    IReadOnlyList<ControlHubMailboxResponse> Mailboxes,
    IReadOnlyList<ControlHubProviderResponse> Providers,
    IReadOnlyList<ControlHubActivityResponse> Activity,
    IReadOnlyList<ControlHubDomainHealthResponse> Domains,
    IReadOnlyList<ControlHubCampaignCapacityResponse> CampaignCapacity);
public sealed record ControlHubAgencyResponse(Guid Id,string Name,string Slug,string Status,string Plan,int Users,int Mailboxes,int EmailsSent,int EmailLimit,int LeadsFound,int LeadLimit,string Health,string Theme);
public sealed record ControlHubUserResponse(Guid Id,Guid CompanyId,string Username,string Name,string Email,string Agency,string Role,string Status,bool MustChangePassword,int? DailyLeadLimit,DateTimeOffset? LastLogin,string[] Modules);
public sealed record ControlHubMailboxResponse(
    Guid Id,Guid CompanyId,string Email,string Agency,string Provider,string Health,string Status,
    int Sent,int Limit,DateTimeOffset? LastSync,string? ProviderStatus=null,string? WarmupStatus=null,
    int? DeliverabilityScore=null,string SenderName="",string ImapHost="",int ImapPort=0,
    string ImapSecurity="",string ImapUsername="",string SmtpHost="",int SmtpPort=0,
    string SmtpSecurity="",bool UseImapCredentials=true,string? SmtpUsername=null,
    int AffectedCampaigns=0,int AffectedProspects=0);
public sealed record ControlHubDomainHealthResponse(string Domain,string Health,string Status,string Spf,string Dkim,string Dmarc,int? DeliverabilityScore,DateTimeOffset CheckedAt,string[] Agencies);
public sealed record ControlHubCampaignCapacityResponse(long Id,Guid CompanyId,string Agency,string Name,string Status,long SentToday,int Limit,long CompanySentToday,int CompanyLimit,long WaitingProspects,IReadOnlyList<ControlHubCampaignMailboxCapacityResponse> Mailboxes);
public sealed record ControlHubCampaignMailboxCapacityResponse(Guid Id,string Email,string Status,bool Selected,long SentToday,int Limit,long CampaignSentToday,long AssignedProspects,long WaitingProspects);
public sealed record ControlHubProviderResponse(string Id,string Agency,string Discovery,string Ai,string Model,bool GoogleKey,bool AiKey,DateTimeOffset? LastChecked,string Health);
public sealed record ControlHubActivityResponse(long Id,DateTimeOffset Time,string Agency,string Actor,string Module,string Action,string Target,string Severity);
public sealed record CreateControlHubCompanyRequest(string Name,string? Slug,string Plan,int EmailLimit,int LeadLimit);
public sealed record UpdateControlHubCompanyRequest(string Name,string Slug,string Status,int EmailLimit,int LeadLimit,string Plan);
public sealed record CreateControlHubUserRequest(Guid CompanyId,string Email,string Username,string FullName,string Role,int? DailyLeadLimit,string[] Modules);
public sealed record UpdateControlHubUserRequest(Guid CompanyId,string Role,bool IsActive,int? DailyLeadLimit,string[] Modules);
public sealed record ControlHubTemporaryPasswordResponse(ControlHubDashboardResponse Dashboard,string TemporaryPassword);
public sealed record UpdateControlHubMailboxRequest(int DailySendingLimit,string Status);
public sealed record CreateMailboxTestRequest(
    string[] Recipients,string Subject,string Body,string? TrackedUrl,string? LinkLabel);
public sealed record MailboxTestSummaryResponse(
    long Id,Guid? MailboxId,string MailboxEmail,string Status,DateTimeOffset CreatedAt,DateTimeOffset? CompletedAt,
    long AudienceCount,long SentCount,long OpenCount,long ReplyCount,long BounceCount,long UnsubscribeCount,
    long CompletedCount,long ClickCount,long TotalClicks,long AutomatedCount,long UncertainCount);
public sealed record MailboxTestRecipientResponse(
    long Id,string Email,string Status,DateTimeOffset? SentAt,bool Opened,bool Clicked,
    DateTimeOffset? RepliedAt,DateTimeOffset? BouncedAt,DateTimeOffset? UnsubscribedAt,string? ErrorMessage,
    string? UnsubscribeFeedbackCode,string? UnsubscribeFeedbackText,DateTimeOffset? UnsubscribeFeedbackAt);
public sealed record MailboxTestDetailsResponse(
    MailboxTestSummaryResponse Summary,string Subject,string Body,string? TrackedUrl,string? LinkLabel,
    IReadOnlyList<MailboxTestRecipientResponse> Recipients);
public sealed record CreateControlHubMailboxRequest(
    Guid CompanyId,string EmailAddress,string SenderName,
    string ImapHost,int ImapPort,string ImapSecurity,string ImapUsername,string ImapPassword,
    string SmtpHost,int SmtpPort,string SmtpSecurity,bool UseImapCredentials,
    string? SmtpUsername,string? SmtpPassword,int DailySendingLimit);
public sealed record UpdateControlHubProviderRequest(string DiscoveryProvider,string IntentProvider,string? PrimaryModel,string? GooglePlacesApiKey,string? PrimaryApiKey);
