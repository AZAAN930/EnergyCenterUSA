namespace Backend.Contracts;

public sealed record WebsiteAccessRequest(bool Enabled);
public sealed record WebsiteSiteRequest(string Name, string Origin, Guid MailboxId, bool Enabled, string? Version);
public sealed record WebsiteResourceRequest(long SiteId, string Code, string Title, string DownloadUrl, string Subject, string Body, bool Enabled, string? Version);
public sealed record WebsiteRetryRequest(Guid MailboxId, string Version);
public sealed record WebsiteResolveRequest(bool Delivered, string Version);
public sealed record WebsiteIntakeRequest(string Email, string Resource, Guid RequestId, Dictionary<string,string>? Source);
public sealed record WebsiteSite(long Id, string Name, string Origin, Guid MailboxId, bool Enabled, string Version);
public sealed record WebsiteResource(long Id, long SiteId, string Code, string Title, string DownloadUrl, string Subject, string Body, bool Enabled, string Version);
public sealed record WebsiteMailbox(Guid Id, string Email, string Status, int DailyLimit, long UsedToday);
public sealed record WebsiteLead(long Id, string Email, string Resource, string Status, string? ErrorCode, string? SenderEmail, Guid MailboxId, DateTimeOffset CreatedAt, DateTimeOffset? SentAt, string Source, string Version);
public sealed record WebsiteAttempt(int Number, Guid MailboxId, string Result, string? ErrorCode, DateTimeOffset StartedAt, DateTimeOffset? CompletedAt);
public sealed record WebsiteLeadPage(IReadOnlyList<WebsiteLead> Items, long Total, int Page);
public sealed record WebsiteDelivery(long Id, Guid CompanyId, Guid MailboxId, Guid Lease, int Attempt, string Email, string Subject, string Body, string DownloadUrl);
