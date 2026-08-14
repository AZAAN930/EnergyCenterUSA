namespace Backend.Contracts;

public sealed record LiveFeedResponse(
    long Id,
    string DisplayId,
    string Name,
    string Type,
    string? Phone,
    string? Email,
    string? Address,
    string? Zipcode,
    string Status,
    DateTimeOffset OpenedAt,
    DateTimeOffset CreatedAt,
    string? EmailSubject,
    string? EmailBody,
    DateTimeOffset UpdatedAt);

public sealed record LiveFeedPageResponse(
    IReadOnlyList<LiveFeedResponse> Items,
    long TotalCount,
    int Page,
    int PageSize);
