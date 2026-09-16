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
    Guid? SourceJobId);

public sealed record ProspectsPageResponse(
    IReadOnlyList<ProspectResponse> Items,
    long TotalCount,
    int Page,
    int PageSize);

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
    Guid? SourceJobId = null);
