namespace Backend.Contracts;

public sealed record ActivityLogResponse(
    long Id,
    string EventType,
    string Source,
    long? ProspectId,
    string? ProspectDisplayId,
    string? ProspectName,
    string? OldStatus,
    string? NewStatus,
    string Message,
    string Actor,
    DateTimeOffset CreatedAt);

public sealed record ActivityLogsPageResponse(
    IReadOnlyList<ActivityLogResponse> Items,
    long TotalCount,
    int Page,
    int PageSize);

public sealed record ScraperRunActivityRequest(
    string Mode,
    string State,
    int ZipCount,
    string? ZipCode = null,
    IReadOnlyList<string>? ZipCodes = null,
    string? BusinessType = null,
    string? FileName = null,
    string? Schedule = null,
    string? ErrorMessage = null);
