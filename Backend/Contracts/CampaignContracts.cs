using System.Text.Json.Serialization;

namespace Backend.Contracts;

public sealed record CampaignAudienceFilters(
    string? Status = null,
    string? Type = null,
    string? SearchField = null,
    string? Search = null,
    DateOnly? CreatedFrom = null,
    DateOnly? CreatedTo = null,
    DateOnly? UpdatedFrom = null,
    DateOnly? UpdatedTo = null,
    Guid? OwnerUserId = null,
    IReadOnlyList<string>? Types = null,
    IReadOnlyList<long>? ProspectIds = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CampaignAudienceRequest(
    string AudienceType,
    string? Category = null,
    CampaignAudienceFilters? Filters = null,
    IReadOnlyList<string>? Categories = null);

public sealed record CampaignAudienceCategoryResponse(string Name, long EligibleCount);

public sealed record CampaignAudienceBatchResponse(
    Guid Id,
    string Name,
    DateTimeOffset CreatedAt,
    string Status,
    long EligibleCount,
    long TotalCount,
    IReadOnlyList<string> Categories,
    IReadOnlyList<string> ZipCodes);

public sealed record CampaignAudienceExclusionsResponse(
    long InvalidEmailCount,
    long UnsubscribedCount,
    long AlreadyEnrolledCount);

public sealed record CampaignAudienceOptionsResponse(
    long TotalEligibleCount,
    CampaignAudienceExclusionsResponse Exclusions,
    IReadOnlyList<CampaignAudienceCategoryResponse> Categories,
    IReadOnlyList<CampaignAudienceBatchResponse> Batches);

public sealed record CampaignAudienceProspectResponse(
    long Id,
    string DisplayId,
    string Name,
    string Type,
    string Email,
    string? Address,
    string? Zipcode,
    string Status,
    Guid? SourceJobId,
    IReadOnlyDictionary<string, string>? CustomFields = null);

public sealed record CampaignRecipientStatusResponse(
    CampaignAudienceProspectResponse Prospect,
    string EnrollmentStatus,
    int CurrentStep,
    int MessageCount,
    int SentCount,
    DateTimeOffset? LastSentAt,
    int OpenCount,
    int ClickCount,
    DateTimeOffset StatusAt,
    string MailboxEmail,
    string? UnsubscribeFeedbackCode,
    string? UnsubscribeFeedbackText);

public sealed record CampaignAudiencePreviewResponse(
    long EligibleCount,
    CampaignAudienceExclusionsResponse Exclusions,
    IReadOnlyList<CampaignAudienceProspectResponse> Prospects);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CreateCampaignRequest(
    string Name,
    IReadOnlyList<Guid> MailboxIds,
    string SendingTimezone,
    CampaignAudienceRequest Audience,
    byte SendingDays = 31,
    string SendingStartTime = "09:00",
    string SendingEndTime = "17:00",
    int DailySendLimit = 50,
    int MinSendIntervalSeconds = 60,
    bool TrackOpens = false,
    bool TrackLinks = false);

public sealed record CampaignDraftResponse(
    long Id,
    string Name,
    string Status,
    Guid MailboxId,
    string SendingTimezone,
    byte SendingDays,
    string SendingStartTime,
    string SendingEndTime,
    int DailySendLimit,
    int MinSendIntervalSeconds,
    bool TrackOpens,
    bool TrackLinks,
    string AudienceType,
    DateTimeOffset CreatedAt,
    DateTimeOffset UpdatedAt);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CampaignStepRequest(
    int DelayMinutes,
    string Subject,
    string HtmlBody,
    string PlainTextBody,
    string DelayMode = "fixed",
    int? DelayMaxMinutes = null,
    string? SendTimeStart = null,
    string? SendTimeEnd = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record UpdateCampaignRequest(
    string Name,
    IReadOnlyList<Guid> MailboxIds,
    string SendingTimezone,
    IReadOnlyList<CampaignStepRequest> Steps,
    CampaignAudienceRequest? Audience = null,
    byte SendingDays = 31,
    string SendingStartTime = "09:00",
    string SendingEndTime = "17:00",
    int DailySendLimit = 50,
    int MinSendIntervalSeconds = 60,
    bool TrackOpens = false,
    bool TrackLinks = false);

public sealed record CampaignStepResponse(
    long Id,
    int Position,
    int DelayMinutes,
    string Subject,
    string HtmlBody,
    string PlainTextBody,
    string DelayMode,
    int? DelayMaxMinutes,
    string? SendTimeStart,
    string? SendTimeEnd);

public sealed record CampaignDetailsResponse(
    long Id,
    string Name,
    string Status,
    Guid MailboxId,
    IReadOnlyList<Guid> MailboxIds,
    string SendingTimezone,
    byte SendingDays,
    string SendingStartTime,
    string SendingEndTime,
    int DailySendLimit,
    int UsedToday,
    int MinSendIntervalSeconds,
    bool TrackOpens,
    bool TrackLinks,
    string AudienceType,
    DateTimeOffset CreatedAt,
    DateTimeOffset UpdatedAt,
    CampaignAudienceRequest Audience,
    IReadOnlyList<CampaignStepResponse> Steps,
    IReadOnlyList<CampaignAudienceProspectResponse> EnrolledProspects,
    IReadOnlyList<CampaignRecipientStatusResponse> RecipientStatuses,
    string? PauseReason);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record TestCampaignRequest(string Email, int StepPosition);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CampaignLaunchRequest(
    string Mode,
    DateOnly? StartDate,
    TimeOnly? StartTime);

public sealed record CampaignTestMessage(
    Guid MailboxId,
    string Subject,
    string HtmlBody,
    string PlainTextBody);

public sealed record CampaignLaunchResponse(
    long CampaignId,
    string Status,
    long EligibleCount,
    CampaignAudienceExclusionsResponse Exclusions,
    DateTimeOffset StartsAt);

public sealed record CampaignSummaryResponse(
    long Id,
    string Name,
    string Status,
    Guid MailboxId,
    string MailboxEmail,
    string AudienceType,
    bool TrackOpens,
    bool TrackLinks,
    int EmailCount,
    long AudienceSize,
    long SentCount,
    long? DeliveredCount,
    long? OpenCount,
    long ReplyCount,
    long? ClickCount,
    long BounceCount,
    long UnsubscribeCount,
    long CompletedCount,
    DateTimeOffset? LaunchedAt,
    DateTimeOffset CreatedAt,
    DateTimeOffset UpdatedAt,
    DateTimeOffset? NextSendAt);

public sealed record CampaignResultsResponse(
    long CampaignId,
    string Name,
    string Status,
    string MailboxEmail,
    int EmailCount,
    long AudienceSize,
    long SentCount,
    long? DeliveredCount,
    long? OpenCount,
    long ReplyCount,
    long? ClickCount,
    long BounceCount,
    long UnsubscribeCount,
    long CompletedCount,
    DateTimeOffset? LaunchedAt);

public sealed record CampaignMessageMetricsResponse(long Pending,long Sent,long Failed,long Overdue);

public sealed record DailyEmailUsageResponse(long UsedToday, int DailyLimit);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CampaignProspectImportRow(
    string Name,
    string Type,
    string Email,
    string? Phone = null,
    string? Address = null,
    string? Website = null,
    string? Zipcode = null,
    string? Status = null,
    string? EmailSubject = null,
    string? EmailBody = null,
    double? Latitude = null,
    double? Longitude = null,
    IReadOnlyDictionary<string,string>? CustomFields = null);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CampaignProspectImportRequest(IReadOnlyList<CampaignProspectImportRow> Rows);

public sealed record CampaignProspectImportResponse(
    IReadOnlyList<ProspectResponse> Prospects,
    int CreatedCount,
    int ExistingCount,
    int SuppressedCount,
    int DuplicateRowCount,
    int NonEmailableCount);
