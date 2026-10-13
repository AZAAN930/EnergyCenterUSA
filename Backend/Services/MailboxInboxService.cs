using Backend.Contracts;
using MailKit;
using MailKit.Net.Imap;
using MailKit.Net.Smtp;
using MailKit.Search;
using MailKit.Security;
using MimeKit;
using MimeKit.Utils;
using System.Text.RegularExpressions;

namespace Backend.Services;

public sealed class MailboxInboxService
{
    private static readonly Regex MessageIdPattern=new(@"<[^<>\s]+@[^<>\s]+>",RegexOptions.Compiled,TimeSpan.FromSeconds(1));
    private const string EmailExpression=@"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}";
    private static readonly Regex EmailPattern=new(EmailExpression,RegexOptions.Compiled|RegexOptions.IgnoreCase,TimeSpan.FromSeconds(1));
    private static readonly Regex FailedRecipientPattern=new(
        @$"(?:delivered\s+to|delivery\s+to|failed[-\s]+recipient|final[-\s]+recipient|original[-\s]+recipient)\s*(?:rfc822\s*;\s*)?(?<email>{EmailExpression})",
        RegexOptions.Compiled|RegexOptions.IgnoreCase,TimeSpan.FromSeconds(1));
    private static readonly Regex PostfixFailedRecipientPattern=new(
        @$"^\s*<(?<email>{EmailExpression})>\s*:\s*(?:host\s+|mailbox\s+|.*\b(?:4|5)\d{{2}}\b)",
        RegexOptions.Compiled|RegexOptions.IgnoreCase|RegexOptions.Multiline,TimeSpan.FromSeconds(1));

    public async Task<IReadOnlyList<CampaignMailboxSignal>> GetCampaignSignalsAsync(MailboxConnectionSettings settings,uint afterUid,int limit,CancellationToken token)
    {
        using var imap=await ConnectImap(settings,token);var inbox=imap.Inbox;await inbox.OpenAsync(FolderAccess.ReadOnly,token);
        var ids=(await inbox.SearchAsync(SearchQuery.All,token)).Where(id=>id.Id>afterUid).OrderBy(id=>id.Id).Take(limit).ToArray();
        var signals=new List<CampaignMailboxSignal>(ids.Length);
        foreach(var uid in ids)
        {
            var message=await inbox.GetMessageAsync(uid,token);
            var sender=message.From.Mailboxes.FirstOrDefault()?.Address?.Trim().ToLowerInvariant();
            var local=sender?.Split('@',2)[0];
            var bounce=local is "mailer-daemon" or "postmaster"
                || message.Subject?.Contains("undeliver",StringComparison.OrdinalIgnoreCase)==true
                || message.Subject?.Contains("delivery status",StringComparison.OrdinalIgnoreCase)==true;
            var failed=ExtractFailedRecipient(message);
            var searchable=string.Join('\n',message.InReplyTo,string.Join(' ',message.References),message.Headers.ToString(),message.TextBody);
            var related=MessageIdPattern.Matches(searchable).Select(match=>match.Value).Where(id=>!string.Equals(id,message.MessageId,StringComparison.OrdinalIgnoreCase)).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
            if(bounce||related.Length>0||!string.IsNullOrWhiteSpace(sender))signals.Add(new(uid.Id,sender,failed,related,message.Date,bounce));
        }
        return signals;
    }

    internal static string? ExtractFailedRecipient(MimeMessage message)
    {
        var deliveryHeaders=new[] { "X-Failed-Recipients", "Final-Recipient", "Original-Recipient" };
        foreach(var headers in new[] { message.Headers }.Concat(message.BodyParts.Select(part=>part.Headers)))
        foreach(var header in deliveryHeaders)
        {
            var match=EmailPattern.Match(headers[header]??string.Empty);
            if(match.Success)return match.Value.ToLowerInvariant();
        }

        foreach(var deliveryStatus in message.BodyParts.OfType<MessageDeliveryStatus>())
        foreach(var statusGroup in deliveryStatus.StatusGroups)
        foreach(var header in deliveryHeaders)
        {
            var match=EmailPattern.Match(statusGroup[header]??string.Empty);
            if(match.Success)return match.Value.ToLowerInvariant();
        }
        // Gmail commonly places the rejected address only in the human-readable
        // delivery notice (for example: "wasn't delivered to user@example.com").
        var body=string.Join('\n',message.TextBody??string.Empty,StripHtml(message.HtmlBody));
        var bodyMatch=FailedRecipientPattern.Match(body);
        if(!bodyMatch.Success)bodyMatch=PostfixFailedRecipientPattern.Match(body);
        return bodyMatch.Success?bodyMatch.Groups["email"].Value.ToLowerInvariant():null;
    }

    public async Task<IReadOnlyList<MailboxMessageSummaryResponse>> GetInboxAsync(MailboxConnectionSettings settings,int limit,CancellationToken token)
    {
        using var imap=await ConnectImap(settings,token);var inbox=imap.Inbox;await inbox.OpenAsync(FolderAccess.ReadOnly,token);
        var ids=await inbox.SearchAsync(SearchQuery.All,token);var selected=ids.TakeLast(limit).Reverse().ToList();
        if(selected.Count==0)return [];
        var summaries=await inbox.FetchAsync(selected,MessageSummaryItems.UniqueId|MessageSummaryItems.Envelope|MessageSummaryItems.Flags|MessageSummaryItems.InternalDate|MessageSummaryItems.BodyStructure|MessageSummaryItems.PreviewText,token);
        return summaries.OrderByDescending(x=>x.InternalDate).Select(x=>new MailboxMessageSummaryResponse(
            x.UniqueId.Id,x.Envelope?.From?.ToString()??"Unknown sender",x.Envelope?.Subject??"(No subject)",x.PreviewText??"",x.InternalDate??x.Envelope?.Date??DateTimeOffset.MinValue,x.Flags?.HasFlag(MessageFlags.Seen)??false,x.Attachments?.Any()??false)).ToArray();
    }

    public async Task<MailboxMessageResponse?> GetMessageAsync(MailboxConnectionSettings settings,uint id,CancellationToken token)
    {
        using var imap=await ConnectImap(settings,token);var inbox=imap.Inbox;await inbox.OpenAsync(FolderAccess.ReadWrite,token);var uid=new UniqueId(id);
        MimeMessage message;try{message=await inbox.GetMessageAsync(uid,token);}catch(MessageNotFoundException){return null;}
        await inbox.AddFlagsAsync(uid,MessageFlags.Seen,true,token);
        return new(id,message.From.ToString(),message.To.Mailboxes.Select(x=>x.Address).ToArray(),message.Cc.Mailboxes.Select(x=>x.Address).ToArray(),message.Subject??"(No subject)",message.TextBody??StripHtml(message.HtmlBody),message.HtmlBody,message.Date,true,message.Attachments.Any());
    }

    public async Task<string> SendAsync(MailboxConnectionSettings settings,SendMailboxMessageRequest request,CancellationToken token)
    {
        var message=new MimeMessage { MessageId = MimeUtils.GenerateMessageId() };message.From.Add(new MailboxAddress(settings.SenderName,settings.EmailAddress));
        foreach(var address in request.To)message.To.Add(MailboxAddress.Parse(address));
        foreach(var address in request.Cc??[])message.Cc.Add(MailboxAddress.Parse(address));
        message.Subject=request.Subject.Trim();
        var plain=new TextPart("plain"){Text=request.Body};
        message.Body=string.IsNullOrWhiteSpace(request.HtmlBody)
            ? plain
            : new MultipartAlternative { plain, new TextPart("html") { Text=request.HtmlBody } };
        if(request.ReplyToMessageId is uint replyId)
        {
            using var imap=await ConnectImap(settings,token);await imap.Inbox.OpenAsync(FolderAccess.ReadOnly,token);
            var original=await imap.Inbox.GetMessageAsync(new UniqueId(replyId),token);
            if(!string.IsNullOrWhiteSpace(original.MessageId)){message.InReplyTo=original.MessageId;message.References.Add(original.MessageId);}
        }
        if (!string.IsNullOrWhiteSpace(request.InReplyToMessageId))
        {
            message.InReplyTo = request.InReplyToMessageId;
            message.References.Add(request.InReplyToMessageId);
        }
        if (!string.IsNullOrWhiteSpace(request.ListUnsubscribeUrl))
        {
            message.Headers.Add("List-Unsubscribe", $"<{request.ListUnsubscribeUrl}>");
            message.Headers.Add("List-Unsubscribe-Post", "List-Unsubscribe=One-Click");
        }
        using(var smtp=new SmtpClient()){await smtp.ConnectAsync(settings.SmtpHost,settings.SmtpPort,Security(settings.SmtpSecurity),token);await smtp.AuthenticateAsync(settings.SmtpUsername,settings.SmtpPassword,token);await smtp.SendAsync(message,token);await smtp.DisconnectAsync(true,token);}
        try{using var imap=await ConnectImap(settings,token);var sent=imap.GetFolder(SpecialFolder.Sent);if(sent is not null)await sent.AppendAsync(message,MessageFlags.Seen,token);}catch{ /* SMTP delivery succeeded; sent-folder sync is best effort. */ }
        return message.MessageId;
    }

    private static async Task<ImapClient> ConnectImap(MailboxConnectionSettings s,CancellationToken token){var client=new ImapClient();try{await client.ConnectAsync(s.ImapHost,s.ImapPort,Security(s.ImapSecurity),token);await client.AuthenticateAsync(s.ImapUsername,s.ImapPassword,token);return client;}catch{client.Dispose();throw;}}
    private static SecureSocketOptions Security(string value)=>value=="ssl_tls"?SecureSocketOptions.SslOnConnect:SecureSocketOptions.StartTls;
    private static string StripHtml(string? html)=>string.IsNullOrWhiteSpace(html)?string.Empty:System.Text.RegularExpressions.Regex.Replace(html,"<[^>]+>"," ").Trim();
}
