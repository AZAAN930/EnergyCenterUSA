namespace Backend.Contracts;

public sealed record LeadPulseEvent<TRecord>(
    string EventId,
    string EventType,
    DateTimeOffset OccurredAt,
    long RecordId,
    TRecord Record);
