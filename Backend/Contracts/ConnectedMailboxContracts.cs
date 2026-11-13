namespace Backend.Contracts;

public sealed record ConnectedMailboxResponse(
    Guid Id,
    Guid CompanyId,
    string Provider,
    string EmailAddress,
    string SenderName,
    string ImapHost,
    int ImapPort,
    string ImapSecurity,
    string ImapUsername,
    string SmtpHost,
    int SmtpPort,
    string SmtpSecurity,
    bool UsesImapCredentials,
    string? SmtpUsername,
    string Status,
    string ConnectivityStatus,
    DateTimeOffset TestedAt,
    DateTimeOffset CreatedAt,
    int DailySendingLimit,
    int UsedToday,
    int CompanyDailySendingLimit,
    int CompanyUsedToday,
    string? ConnectivityIssue = null);

public sealed record ConnectConnectedMailboxRequest(
    string EmailAddress,
    string SenderName,
    string ImapHost,
    int ImapPort,
    string ImapSecurity,
    string ImapUsername,
    string ImapPassword,
    string SmtpHost,
    int SmtpPort,
    string SmtpSecurity,
    bool UseImapCredentials,
    string? SmtpUsername,
    string? SmtpPassword,
    int DailySendingLimit = 100,
    Guid? MailboxId = null);

public sealed record UpdateConnectedMailboxRequest(int DailySendingLimit, string Status);

public sealed record MailboxConnectionSettings(
    Guid MailboxId,
    string EmailAddress,
    string SenderName,
    string ImapHost,
    int ImapPort,
    string ImapSecurity,
    string ImapUsername,
    string ImapPassword,
    string SmtpHost,
    int SmtpPort,
    string SmtpSecurity,
    string SmtpUsername,
    string SmtpPassword);

public sealed record MailboxMessageSummaryResponse(long Id,string From,string Subject,string Preview,DateTimeOffset ReceivedAt,bool IsRead,bool HasAttachments,bool IsDeliveryFailure,string? FailedRecipient,string? FailureReason,bool IsPermanentFailure,Guid? MailboxId=null,string? MailboxEmail=null);
public sealed record MailboxReplyResponse(string MessageId,string Body,DateTimeOffset SentAt);
public sealed record MailboxMessageResponse(long Id,string From,IReadOnlyList<string> To,IReadOnlyList<string> Cc,string Subject,string Body,string? HtmlBody,DateTimeOffset ReceivedAt,bool IsRead,bool HasAttachments,bool IsDeliveryFailure,string? FailedRecipient,string? FailureReason,bool IsPermanentFailure,IReadOnlyList<MailboxReplyResponse>? Replies=null,string? ReplyHistoryError=null,IReadOnlyList<InboxThreadMessage>? ThreadMessages=null);
public sealed record SendMailboxMessageRequest(
    IReadOnlyList<string> To,
    IReadOnlyList<string>? Cc,
    string Subject,
    string Body,
    uint? ReplyToMessageId,
    string? HtmlBody=null,
    string? InReplyToMessageId=null,
    string? ListUnsubscribeUrl=null);
public sealed record CampaignMailboxSignal(uint Uid,string? SenderEmail,string? FailedRecipient,IReadOnlyList<string> RelatedMessageIds,DateTimeOffset ReceivedAt,bool IsBounce);
