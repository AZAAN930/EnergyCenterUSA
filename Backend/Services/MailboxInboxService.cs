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

public sealed class MailboxInboxService(ILogger<MailboxInboxService> logger)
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

    internal sealed record DeliveryFailureInfo(bool IsDeliveryFailure,string? FailedRecipient,string? Reason,bool IsPermanent);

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

    internal static DeliveryFailureInfo ClassifyDeliveryFailure(MimeMessage message)
    {
        var sender=message.From.Mailboxes.FirstOrDefault()?.Address?.Trim();
        var local=sender?.Split('@',2)[0];
        var subject=message.Subject??string.Empty;
        var content=string.Join('\n',subject,message.TextBody??string.Empty,StripHtml(message.HtmlBody),message.Headers.ToString());
        var isFailure=local is not null && (local.Equals("mailer-daemon",StringComparison.OrdinalIgnoreCase)||local.Equals("postmaster",StringComparison.OrdinalIgnoreCase))
            || subject.Contains("undeliver",StringComparison.OrdinalIgnoreCase)
            || subject.Contains("delivery status notification",StringComparison.OrdinalIgnoreCase)
            || message.BodyParts.OfType<MessageDeliveryStatus>().Any();
        if(!isFailure)return new(false,null,null,false);

        var temporary=Regex.IsMatch(content,@"\b4\d{2}(?:[ .-]\d(?:[ .-]\d)?)?\b|temporar(?:y|ily)|try again|mailbox (?:is )?full|quota",RegexOptions.IgnoreCase,TimeSpan.FromSeconds(1));
        var reason=Regex.IsMatch(content,@"5[ .-]?1[ .-]?[01]|user unknown|unknown (?:to )?address|address (?:couldn't|could not) be found|does not exist|no such user",RegexOptions.IgnoreCase,TimeSpan.FromSeconds(1))?"Address not found"
            :Regex.IsMatch(content,@"sender not allowed|not (?:an )?allowed sender|only accepts messages|access denied|not authorized",RegexOptions.IgnoreCase,TimeSpan.FromSeconds(1))?"Sender not allowed"
            :Regex.IsMatch(content,@"mailbox (?:is )?full|quota exceeded|over quota",RegexOptions.IgnoreCase,TimeSpan.FromSeconds(1))?"Mailbox full"
            :Regex.IsMatch(content,@"blocked|rejected.*policy|spam|prohibited",RegexOptions.IgnoreCase,TimeSpan.FromSeconds(1))?"Message blocked"
            :temporary?"Temporary delivery problem":"Delivery failed";
        return new(true,ExtractFailedRecipient(message),reason,!temporary);
    }

    public async Task<IReadOnlyList<MailboxMessageSummaryResponse>> GetInboxAsync(MailboxConnectionSettings settings,int limit,CancellationToken token)
    {
        using var imap=await ConnectImap(settings,token);var inbox=imap.Inbox;await inbox.OpenAsync(FolderAccess.ReadOnly,token);
        var ids=await inbox.SearchAsync(SearchQuery.All,token);var selected=ids.TakeLast(limit).Reverse().ToList();
        if(selected.Count==0)return [];
        var summaries=await inbox.FetchAsync(selected,MessageSummaryItems.UniqueId|MessageSummaryItems.Envelope|MessageSummaryItems.Flags|MessageSummaryItems.InternalDate|MessageSummaryItems.BodyStructure|MessageSummaryItems.PreviewText,token);
        var responses=new List<MailboxMessageSummaryResponse>(summaries.Count);
        foreach(var summary in summaries.OrderByDescending(x=>x.InternalDate))
        {
            var from=summary.Envelope?.From?.ToString()??"Unknown sender";
            var subject=summary.Envelope?.Subject??"(No subject)";
            var likelyFailure=IsLikelyDeliveryFailure(from,subject);
            var failure=likelyFailure?ClassifyDeliveryFailure(await inbox.GetMessageAsync(summary.UniqueId,token)):new(false,null,null,false);
            responses.Add(new(summary.UniqueId.Id,from,subject,summary.PreviewText??"",summary.InternalDate??summary.Envelope?.Date??DateTimeOffset.MinValue,summary.Flags?.HasFlag(MessageFlags.Seen)??false,summary.Attachments?.Any()??false,failure.IsDeliveryFailure,failure.FailedRecipient,failure.Reason,failure.IsPermanent));
        }
        return responses;
    }

    public async Task<MailboxMessageResponse?> GetMessageAsync(MailboxConnectionSettings settings,uint id,CancellationToken token)
    {
        using var imap=await ConnectImap(settings,token);var inbox=imap.Inbox;await inbox.OpenAsync(FolderAccess.ReadWrite,token);var uid=new UniqueId(id);
        MimeMessage message;try{message=await inbox.GetMessageAsync(uid,token);}catch(MessageNotFoundException){return null;}
        await inbox.AddFlagsAsync(uid,MessageFlags.Seen,true,token);
        var failure=ClassifyDeliveryFailure(message);
        var replies=new List<MailboxReplyResponse>();
        string? replyHistoryError=null;
        if(!string.IsNullOrWhiteSpace(message.MessageId))
        {
            try
            {
                var sent=imap.GetFolder(SpecialFolder.Sent);
                if(sent is null)replyHistoryError="Reply history is unavailable: this mailbox does not expose a Sent folder.";
                else
                {
                    await sent.OpenAsync(FolderAccess.ReadOnly,token);
                    var matches=await sent.SearchAsync(SearchQuery.HeaderContains("In-Reply-To",message.MessageId).Or(SearchQuery.HeaderContains("References",message.MessageId)),token);
                    foreach(var match in matches)
                    {
                        var reply=await sent.GetMessageAsync(match,token);
                        if(IsReplyTo(reply,message.MessageId,settings.EmailAddress))
                            replies.Add(new(reply.MessageId??match.ToString(),reply.TextBody??StripHtml(reply.HtmlBody),reply.Date));
                    }
                }
            }
            catch(Exception exception)when(exception is not OperationCanceledException)
            {
                logger.LogWarning(exception,"Could not load sent replies for mailbox {MailboxId}",settings.MailboxId);
                replyHistoryError="Reply history could not be loaded from your mailbox. Reopen the conversation to try again.";
            }
        }
        else replyHistoryError="Reply history is unavailable because the incoming email has no Message-ID.";
        return new(id,message.From.ToString(),message.To.Mailboxes.Select(x=>x.Address).ToArray(),message.Cc.Mailboxes.Select(x=>x.Address).ToArray(),message.Subject??"(No subject)",message.TextBody??StripHtml(message.HtmlBody),message.HtmlBody,message.Date,true,message.Attachments.Any(),failure.IsDeliveryFailure,failure.FailedRecipient,failure.Reason,failure.IsPermanent,replies.DistinctBy(reply=>reply.MessageId).OrderBy(reply=>reply.SentAt).ToArray(),replyHistoryError);
    }

    internal static bool IsReplyTo(MimeMessage reply,string originalMessageId,string mailboxEmail)=>
        reply.From.Mailboxes.Any(sender=>string.Equals(sender.Address,mailboxEmail,StringComparison.OrdinalIgnoreCase))
        && (string.Equals(reply.InReplyTo,originalMessageId,StringComparison.Ordinal)
            || reply.References.Contains(originalMessageId));

    public Task<string> SendAsync(MailboxConnectionSettings settings,SendMailboxMessageRequest request,CancellationToken token)
        => SendCoreAsync(settings,request,token,null,null,null);

    internal Task<string> SendManualAsync(MailboxConnectionSettings settings,SendMailboxMessageRequest request,
        string messageId,IReadOnlyList<string> references,Action accepted,CancellationToken token)
        => SendCoreAsync(settings,request,token,messageId,references,accepted);

    private async Task<string> SendCoreAsync(MailboxConnectionSettings settings,SendMailboxMessageRequest request,
        CancellationToken token,string? messageId,IReadOnlyList<string>? references,Action? accepted)
    {
        var message=new MimeMessage { MessageId = messageId ?? MimeUtils.GenerateMessageId() };message.From.Add(new MailboxAddress(settings.SenderName,settings.EmailAddress));
        if(references is not null)foreach(var reference in references)message.References.Add(reference);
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
            if(!message.References.Contains(request.InReplyToMessageId))message.References.Add(request.InReplyToMessageId);
        }
        if (!string.IsNullOrWhiteSpace(request.ListUnsubscribeUrl))
        {
            message.Headers.Add("List-Unsubscribe", $"<{request.ListUnsubscribeUrl}>");
            message.Headers.Add("List-Unsubscribe-Post", "List-Unsubscribe=One-Click");
        }
        using(var smtp=new SmtpClient())
        {
            await smtp.ConnectAsync(settings.SmtpHost,settings.SmtpPort,Security(settings.SmtpSecurity),token);
            await smtp.AuthenticateAsync(settings.SmtpUsername,settings.SmtpPassword,token);
            await smtp.SendAsync(message,token);
            accepted?.Invoke();
            try { await smtp.DisconnectAsync(true,token); }
            catch(Exception exception)when(accepted is not null)
            { logger.LogWarning(exception,"Manual email was accepted but SMTP disconnect failed for mailbox {MailboxId}",settings.MailboxId); }
        }
        if(accepted is not null)return message.MessageId;
        try
        {
            using var imap=await ConnectImap(settings,token);
            var sent=imap.GetFolder(SpecialFolder.Sent);
            if(sent is null)logger.LogWarning("SMTP delivery succeeded but mailbox {MailboxId} does not expose a Sent folder",settings.MailboxId);
            else await sent.AppendAsync(message,MessageFlags.Seen,token);
        }
        catch(Exception exception)
        {
            // SMTP already succeeded; reporting failure could cause duplicate delivery on retry.
            logger.LogWarning(exception,"SMTP delivery succeeded but the Sent copy could not be saved for mailbox {MailboxId}",settings.MailboxId);
        }
        return message.MessageId;
    }

    internal static async Task<ImapClient> ConnectImap(MailboxConnectionSettings s,CancellationToken token){var client=new ImapClient();try{await client.ConnectAsync(s.ImapHost,s.ImapPort,Security(s.ImapSecurity),token);await client.AuthenticateAsync(s.ImapUsername,s.ImapPassword,token);return client;}catch{client.Dispose();throw;}}
    private static bool IsLikelyDeliveryFailure(string from,string subject)=>Regex.IsMatch(from,@"\b(?:mailer-daemon|postmaster)@",RegexOptions.IgnoreCase,TimeSpan.FromSeconds(1))||subject.Contains("undeliver",StringComparison.OrdinalIgnoreCase)||subject.Contains("delivery status",StringComparison.OrdinalIgnoreCase);
    private static SecureSocketOptions Security(string value)=>value=="ssl_tls"?SecureSocketOptions.SslOnConnect:SecureSocketOptions.StartTls;
    internal static string StripHtml(string? html)=>string.IsNullOrWhiteSpace(html)?string.Empty:System.Text.RegularExpressions.Regex.Replace(html,"<[^>]+>"," ").Trim();
}
