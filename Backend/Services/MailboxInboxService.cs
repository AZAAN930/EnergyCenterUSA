using Backend.Contracts;
using MailKit;
using MailKit.Net.Imap;
using MailKit.Net.Smtp;
using MailKit.Search;
using MailKit.Security;
using MimeKit;

namespace Backend.Services;

public sealed class MailboxInboxService
{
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

    public async Task SendAsync(MailboxConnectionSettings settings,SendMailboxMessageRequest request,CancellationToken token)
    {
        var message=new MimeMessage();message.From.Add(new MailboxAddress(settings.SenderName,settings.EmailAddress));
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
        using(var smtp=new SmtpClient()){await smtp.ConnectAsync(settings.SmtpHost,settings.SmtpPort,Security(settings.SmtpSecurity),token);await smtp.AuthenticateAsync(settings.SmtpUsername,settings.SmtpPassword,token);await smtp.SendAsync(message,token);await smtp.DisconnectAsync(true,token);}
        try{using var imap=await ConnectImap(settings,token);var sent=imap.GetFolder(SpecialFolder.Sent);if(sent is not null)await sent.AppendAsync(message,MessageFlags.Seen,token);}catch{ /* SMTP delivery succeeded; sent-folder sync is best effort. */ }
    }

    private static async Task<ImapClient> ConnectImap(MailboxConnectionSettings s,CancellationToken token){var client=new ImapClient();try{await client.ConnectAsync(s.ImapHost,s.ImapPort,Security(s.ImapSecurity),token);await client.AuthenticateAsync(s.ImapUsername,s.ImapPassword,token);return client;}catch{client.Dispose();throw;}}
    private static SecureSocketOptions Security(string value)=>value=="ssl_tls"?SecureSocketOptions.SslOnConnect:SecureSocketOptions.StartTls;
    private static string StripHtml(string? html)=>string.IsNullOrWhiteSpace(html)?string.Empty:System.Text.RegularExpressions.Regex.Replace(html,"<[^>]+>"," ").Trim();
}
