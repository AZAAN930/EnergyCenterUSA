namespace Backend.Contracts;

public sealed record InboxEmailContent(
    string? MessageId, string? InReplyTo, IReadOnlyList<string> References,
    string From, IReadOnlyList<string> To, IReadOnlyList<string> Cc,
    string Subject, string Body, string? HtmlBody, string Preview,
    bool HasAttachments, bool IsDeliveryFailure, string? FailedRecipient,
    string? FailureReason, bool IsPermanentFailure);

public sealed record StoredInboxEmail(long Id, Guid CompanyId, Guid MailboxId, string Folder,
    long? UidValidity, long? ProviderUid, InboxEmailContent Content, DateTimeOffset ReceivedAt,
    bool IsRead, string DeliveryStatus, Guid? ClientRequestId = null, long? ReplyToId = null);

public sealed record InboxFolderState(Guid MailboxId, string Folder, string? FolderPath,
    long? UidValidity, long LastUid, long? BackfillBeforeUid, bool InitialSyncComplete,
    DateTimeOffset? LastSyncedAt, DateTimeOffset? LastReconciledAt, string? LastError);

public sealed record InboxThreadMessage(long Id, string From, string Body, string? HtmlBody,
    DateTimeOffset ReceivedAt, bool IsOutgoing, string DeliveryStatus);

public sealed record InboxWorkspaceResponse(bool DatabaseEnabled,
    IReadOnlyList<MailboxMessageSummaryResponse> Items, IReadOnlyList<InboxFolderState> Sync,
    bool HasMore);

public sealed record StoredInboxSendRequest(IReadOnlyList<string> To, IReadOnlyList<string>? Cc,
    string Subject, string Body, long? ReplyToMessageId, Guid ClientRequestId);

public sealed record InboxSendResult(long Id, string DeliveryStatus);
public sealed record InboxChangedEvent(string EventId, Guid MailboxId);
public sealed record InboxContact(string Email,string Name,string Type);
public sealed record InboxCampaignActivity(long Id,string Name,string CampaignStatus,string EnrollmentStatus,
    int CurrentStep,int MessageCount,int SentCount,DateTimeOffset? LastSentAt,int OpenCount,int ClickCount,
    DateTimeOffset StatusAt,string MailboxEmail);
