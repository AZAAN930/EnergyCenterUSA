namespace Backend.Contracts;

public sealed record DndEmailResponse(long Id,string Email,long? ProspectId,string? ProspectDisplayId,string? ProspectName,string Source,string? Reason,DateTimeOffset UnsubscribedAt);
