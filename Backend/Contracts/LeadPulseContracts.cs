namespace Backend.Contracts;

public sealed record LeadPulseEvent<TRecord>(
    string EventId,
    string EventType,
    DateTimeOffset OccurredAt,
    long RecordId,
    TRecord Record,
    Guid? JobId = null);

public sealed record LeadSearchJobProgressRequest(
    string EventId,
    Guid JobId,
    string Status,
    int TargetLeads,
    int VerifiedLeads,
    int ReservedLeads,
    int DeliveredLeads,
    int SerperRequests,
    string? CurrentZip,
    int TotalZips,
    int ExhaustedZips,
    string? FailureSummary,
    DateTimeOffset OccurredAt);

public sealed record LeadSearchJobProgressEvent(
    string EventId,
    string EventType,
    DateTimeOffset OccurredAt,
    Guid JobId,
    string Status,
    int TargetLeads,
    int VerifiedLeads,
    int ReservedLeads,
    int DeliveredLeads,
    int SerperRequests,
    string? CurrentZip,
    int TotalZips,
    int ExhaustedZips,
    string? FailureSummary);
