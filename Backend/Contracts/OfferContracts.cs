namespace Backend.Contracts;

public sealed record OfferResponse(
    long Id,
    string Name,
    string EmailSubject,
    string EmailBody,
    bool IsActive,
    string ApprovalStatus,
    string CreatedBy,
    DateTimeOffset CreatedAt,
    DateTimeOffset UpdatedAt,
    string? ReviewedBy,
    DateTimeOffset? ReviewedAt,
    string? ReviewReason);

public sealed record CreateOfferRequest(string Name, string EmailSubject, string EmailBody);

public sealed record UpdateOfferRequest(string Name, string EmailSubject, string EmailBody);

public sealed record UpdateOfferStatusRequest(bool IsActive);

public sealed record ReviewOfferRequest(bool IsApproved, string Reason);
