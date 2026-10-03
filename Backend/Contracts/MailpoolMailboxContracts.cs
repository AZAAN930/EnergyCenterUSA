namespace Backend.Contracts;

public sealed record MailpoolMailboxResponse(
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
    DateTimeOffset TestedAt,
    DateTimeOffset CreatedAt);

public sealed record ConnectMailpoolMailboxRequest(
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
    string? SmtpPassword);

public sealed record MailpoolConnectionSettings(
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
