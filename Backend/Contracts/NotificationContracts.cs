namespace Backend.Contracts;

public sealed record NotificationResponse(
    long Id,
    string Kind,
    string Title,
    string Message,
    long? ProspectId,
    long? CampaignId,
    DateTimeOffset CreatedAt,
    bool Read);

public sealed record NotificationsPageResponse(
    IReadOnlyList<NotificationResponse> Items,
    long UnreadCount,
    long? NextCursor);
