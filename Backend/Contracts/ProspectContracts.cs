namespace Backend.Contracts;

public sealed record ProspectResponse(
    long Id,
    string DisplayId,
    string Name,
    string Type,
    string? Phone,
    string? Email,
    string? Address,
    string? Zipcode,
    string Status,
    DateTimeOffset CreatedAt,
    DateTimeOffset UpdatedAt);

public sealed record ProspectsPageResponse(
    IReadOnlyList<ProspectResponse> Items,
    long TotalCount,
    int Page,
    int PageSize);

public sealed record UpdateProspectStatusRequest(string Status);

public sealed record CreateProspectRequest(
    string Name,
    string Type,
    string? Phone = null,
    string? Email = null,
    string? Address = null,
    string? Zipcode = null,
    string? Status = null);
