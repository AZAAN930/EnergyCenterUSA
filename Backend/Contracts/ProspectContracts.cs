using System.Text.Json.Serialization;

namespace Backend.Contracts;

public sealed record ProspectResponse(
    long Id,
    string DisplayId,
    string Name,
    string Type,
    string? Phone,
    string? Email,
    string? Address,
    string? Website,
    string? Zipcode,
    string Status,
    DateTimeOffset CreatedAt,
    DateTimeOffset UpdatedAt,
    string? EmailSubject,
    string? EmailBody,
    Guid? SourceJobId,
    double? Latitude,
    double? Longitude,
    IReadOnlyDictionary<string,string>? CustomFields = null);

public sealed record ProspectsPageResponse(
    IReadOnlyList<ProspectResponse> Items,
    long TotalCount,
    long AvailableTotalCount,
    int Page,
    int PageSize,
    long FollowUpNeededCount,
    long NoResponseCount,
    long EngagedOpenedCount,
    long RepliesToHandleCount,
    IReadOnlyList<string> CustomFieldColumns);

public sealed record ProspectMapPointResponse(
    long Id,
    string Name,
    string Type,
    string Status,
    string Zipcode,
    string? Address,
    string? Website,
    double Latitude,
    double Longitude);

public sealed record ProspectMapResponse(
    IReadOnlyList<ProspectMapPointResponse> Items,
    int OmittedCount);

public sealed record OverviewProspectResponse(
    long Id,
    string Name,
    string Type,
    string? Zipcode,
    string Status,
    DateTimeOffset CreatedAt,
    DateTimeOffset UpdatedAt);

public sealed record OverviewActivityResponse(
    DateOnly Date,
    long Prospects,
    long Sent,
    long Opened);

public sealed record OverviewRankingResponse(
    string Label,
    long Value);

public sealed record ProspectOverviewResponse(
    IReadOnlyList<OverviewProspectResponse> Prospects,
    IReadOnlyList<OverviewActivityResponse> Activity,
    long TotalCount,
    long QueuedCount,
    long SentCount,
    long OpenedCount,
    long CampaignSentCount,
    long CampaignOpenCount,
    long CampaignReplyCount,
    IReadOnlyList<ProspectMapPointResponse> MapPoints,
    int OmittedCount,
    IReadOnlyList<OverviewRankingResponse> Categories,
    IReadOnlyList<OverviewRankingResponse> Cities);

public sealed record UpdateProspectStatusRequest(string Status);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record UpdateProspectEmailContentRequest(
    string EmailSubject,
    string EmailBody);

public sealed record ProspectEmailContentResponse(
    long Id,
    string DisplayId,
    string EmailSubject,
    string EmailBody,
    DateTimeOffset UpdatedAt);

public sealed record CreateProspectRequest(
    string Name,
    string Type,
    string? Phone = null,
    string? Email = null,
    string? Address = null,
    string? Website = null,
    string? Zipcode = null,
    string? Status = null,
    Guid? SourceJobId = null,
    double? Latitude = null,
    double? Longitude = null);
