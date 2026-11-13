using Backend.Contracts;
using Backend.Data;
using MailKit.Security;
using MimeKit;
using MimeKit.Utils;

namespace Backend.Services;

public sealed class InboxDeliveryService(InboxRepository repository,MailboxInboxService sender,
    ILogger<InboxDeliveryService> logger)
{
    public async Task<InboxSendResult> SendAsync(MailboxConnectionSettings mailbox,StoredInboxSendRequest request,CancellationToken token)
    {
        StoredInboxEmail? original=null;
        if(request.ReplyToMessageId is long replyId)
        {
            original=await repository.FindAsync(mailbox.MailboxId,replyId,token)
                ?? throw new ArgumentException("The message is no longer available in this mailbox.");
            if(original.Content.IsDeliveryFailure)throw new ArgumentException("Automated delivery reports cannot receive replies.");
        }
        var references=original?.Content.References.ToList()??[];
        if(original?.Content.MessageId is string parent && !references.Contains(parent))references.Add(parent);
        var content=new InboxEmailContent(MimeUtils.GenerateMessageId(),original?.Content.MessageId,references,
            new MailboxAddress(mailbox.SenderName,mailbox.EmailAddress).ToString(),request.To,request.Cc??[],
            request.Subject.Trim(),request.Body,null,request.Body[..Math.Min(request.Body.Length,240)],false,false,null,null,false);
        var (email,created)=await repository.CreateOutgoingAsync(mailbox.MailboxId,request.ClientRequestId,
            request.ReplyToMessageId,content,token);
        if(!created)
        {
            if(email.Content.Body!=request.Body || email.Content.Subject!=request.Subject.Trim()
                || email.ReplyToId!=request.ReplyToMessageId || !email.Content.To.SequenceEqual(request.To)
                || !email.Content.Cc.SequenceEqual(request.Cc??[]))
                throw new ArgumentException("This request identifier already belongs to a different message.");
            return new(email.Id,email.DeliveryStatus);
        }

        var accepted=false;
        var status="unknown";
        try
        {
            await sender.SendManualAsync(mailbox,new(request.To,request.Cc,content.Subject,request.Body,null,null,content.InReplyTo),
                content.MessageId!,references,()=>accepted=true,token);
            status="sent";
        }
        catch(AuthenticationException)
        {
            status="failed";
        }
        catch(Exception exception)
        {
            status=accepted?"sent":"unknown";
            logger.LogWarning(exception,"Manual inbox delivery {MessageId} ended with {Status}; no automatic resend",email.Id,status);
        }
        // The HTTP request may have ended after SMTP accepted the email; preserve its outcome independently.
        using var cleanup=new CancellationTokenSource(TimeSpan.FromSeconds(10));
        try { await repository.SetDeliveryAsync(email,status,cleanup.Token); }
        catch(Exception exception)
        { logger.LogError(exception,"Could not record delivery outcome for inbox email {MessageId}; background sync must reconcile it",email.Id); }
        return new(email.Id,status);
    }
}
