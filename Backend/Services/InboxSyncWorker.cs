using Backend.Contracts;
using Backend.Data;
using MailKit;
using MailKit.Net.Imap;
using MailKit.Search;
using MimeKit;
using System.Security.Cryptography;
using System.Text;
using System.Diagnostics;

namespace Backend.Services;

public sealed class InboxSyncWorker(IServiceScopeFactory scopes,IConfiguration configuration,
    ILogger<InboxSyncWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken token)
    {
        while(!token.IsCancellationRequested)
        {
            try
            {
                if(configuration.GetValue("Inbox:SyncEnabled",true))
                {
                    await using var scope=scopes.CreateAsyncScope();
                    var due=await scope.ServiceProvider.GetRequiredService<InboxRepository>().DueMailboxesAsync(token);
                    await Parallel.ForEachAsync(due,new ParallelOptions { MaxDegreeOfParallelism=3,CancellationToken=token },
                        async (mailbox,cancellation)=>await SyncAsync(mailbox.CompanyId,mailbox.MailboxId,due.Count<=3,cancellation));
                }
            }
            catch(OperationCanceledException)when(token.IsCancellationRequested){ break; }
            catch(Exception exception){ logger.LogWarning(exception,"Inbox background synchronization failed"); }
            await Task.Delay(TimeSpan.FromSeconds(10),token);
        }
    }

    private async Task SyncAsync(Guid companyId,Guid mailboxId,bool watchForChanges,CancellationToken stopping)
    {
        await using var scope=scopes.CreateAsyncScope();
        var repository=scope.ServiceProvider.GetRequiredService<InboxRepository>();
        var lease=Guid.NewGuid();
        if(!await repository.AcquireAsync(companyId,mailboxId,lease,stopping))return;
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(stopping);
        timeout.CancelAfter(TimeSpan.FromSeconds(90));
        var token=timeout.Token;
        var failed=false;
        var started=Stopwatch.GetTimestamp();
        try
        {
            var settings=await scope.ServiceProvider.GetRequiredService<ConnectedMailboxRepository>()
                .GetConnectionSettingsAsync(companyId,mailboxId,token);
            if(settings is null)return;
            using var imap=await MailboxInboxService.ConnectImap(settings,token);
            imap.Timeout=30000;
            var sourceKey=SHA256.HashData(Encoding.UTF8.GetBytes(string.Join('\n',settings.ImapHost.ToLowerInvariant(),
                settings.ImapPort.ToString(System.Globalization.CultureInfo.InvariantCulture),settings.ImapUsername,settings.EmailAddress.ToLowerInvariant())));
            var caughtUp=await SyncFolderAsync(repository,imap.Inbox,companyId,mailboxId,"inbox",lease,token,sourceKey);
            var sent=await FindSentAsync(imap,token);
            if(sent is null)await repository.FolderErrorAsync(companyId,mailboxId,"sent","The mail server does not expose a Sent folder.",token);
            else
            {
                try { await SyncFolderAsync(repository,sent,companyId,mailboxId,"sent",lease,token,sourceKey); }
                catch(Exception exception)when(exception is not OperationCanceledException)
                {
                    logger.LogWarning(exception,"Sent folder sync failed for mailbox {MailboxId}",mailboxId);
                    await repository.FolderErrorAsync(companyId,mailboxId,"sent","Sent history could not be synchronized. Retrying in the background.",token);
                }
            }
            // Only idle when no other mailbox is waiting for a worker slot.
            if(watchForChanges && caughtUp && Stopwatch.GetElapsedTime(started)<TimeSpan.FromSeconds(50)
                && imap.Capabilities.HasFlag(ImapCapabilities.Idle) && !token.IsCancellationRequested)
            {
                await imap.Inbox.OpenAsync(FolderAccess.ReadWrite,token);
                using var done=new CancellationTokenSource(TimeSpan.FromSeconds(15));
                var changed=false;
                EventHandler<EventArgs> onChanged=(_,_)=>{changed=true;done.Cancel();};
                imap.Inbox.CountChanged+=onChanged;
                try { await imap.IdleAsync(done.Token,token); }
                finally { imap.Inbox.CountChanged-=onChanged; }
                if(changed)await SyncFolderAsync(repository,imap.Inbox,companyId,mailboxId,"inbox",lease,token,sourceKey);
            }
        }
        catch(Exception exception)
        {
            failed=true;
            logger.LogWarning(exception,"Inbox sync failed for mailbox {MailboxId}; stored messages remain available",mailboxId);
            using var cleanup=new CancellationTokenSource(TimeSpan.FromSeconds(5));
            var message=exception is CryptographicException
                ? "The existing mailbox encryption key is unavailable in this backend environment. An administrator must restore the configured key."
                : "Mailbox synchronization failed. Stored messages remain available; retrying automatically.";
            await repository.FolderErrorAsync(companyId,mailboxId,"inbox",message,cleanup.Token);
        }
        finally
        {
            using var cleanup=new CancellationTokenSource(TimeSpan.FromSeconds(5));
            await repository.ReleaseAsync(companyId,mailboxId,lease,failed,cleanup.Token);
        }
    }

    internal static async Task<IMailFolder?> FindSentAsync(ImapClient imap,CancellationToken token)
    {
        if((imap.Capabilities & ImapCapabilities.SpecialUse)!=0 || (imap.Capabilities & ImapCapabilities.XList)!=0)
        {
            var sent=imap.GetFolder(SpecialFolder.Sent);
            if(sent is not null)return sent;
        }
        foreach(var space in imap.PersonalNamespaces)
        {
            var folders=await imap.GetFoldersAsync(space,StatusItems.None,false,token);
            var sent=folders.FirstOrDefault(folder=>folder.Attributes.HasFlag(FolderAttributes.Sent))
                ?? folders.FirstOrDefault(folder=>folder.Name is "Sent" or "Sent Items" or "Sent Messages");
            if(sent is not null)return sent;
        }
        return null;
    }

    private static async Task<bool> SyncFolderAsync(InboxRepository repository,IMailFolder folder,
        Guid companyId,Guid mailboxId,string role,Guid lease,CancellationToken token,byte[] sourceKey)
    {
        await folder.OpenAsync(FolderAccess.ReadWrite,token);
        if(folder.UidValidity==0)throw new InvalidOperationException("The mail server returned no UID validity.");
        var state=await repository.PrepareFolderAsync(companyId,mailboxId,role,folder.FullName,folder.UidValidity,token,sourceKey);
        var pending=await repository.PendingReadsAsync(companyId,mailboxId,role,folder.UidValidity,token);
        if(pending.Count>0)
        {
            await folder.AddFlagsAsync(pending.Select(p=>new UniqueId(p.Uid)).ToArray(),MessageFlags.Seen,true,token);
            await repository.CompleteReadsAsync(companyId,mailboxId,pending.Select(p=>p.Id).ToArray(),token);
        }

        var high=state.LastUid;
        var before=state.BackfillBeforeUid;
        var complete=state.InitialSyncComplete;
        IList<UniqueId> found;
        if(high==0)found=await folder.SearchAsync(SearchQuery.All,token);
        else if(high<uint.MaxValue)found=await folder.SearchAsync(SearchQuery.Uids(new UniqueIdRange(new UniqueId((uint)(high+1)),UniqueId.MaxValue)),token);
        else found=[];
        var newIds=found.Where(uid=>uid.Id>high).OrderByDescending(uid=>uid.Id).Take(high==0?50:100).ToArray();
        // New mail is drained in ascending order after the first recent-history batch.
        if(high>0)newIds=found.Where(uid=>uid.Id>high).OrderBy(uid=>uid.Id).Take(100).ToArray();
        var selected=new List<UniqueId>(newIds);
        if(high==0)
        {
            high=newIds.Select(uid=>(long)uid.Id).DefaultIfEmpty(0).Max();
            before=newIds.Select(uid=>(long)uid.Id).DefaultIfEmpty(1).Min();
            complete=found.Count<=newIds.Length;
        }
        else
        {
            high=Math.Max(high,newIds.Select(uid=>(long)uid.Id).DefaultIfEmpty(0).Max());
            if(!complete && before is >1)
            {
                var older=await folder.SearchAsync(SearchQuery.Uids(new UniqueIdRange(UniqueId.MinValue,new UniqueId((uint)(before-1)))),token);
                var batch=older.Where(uid=>uid.Id<before).OrderByDescending(uid=>uid.Id).Take(50).ToArray();
                selected.AddRange(batch);
                before=batch.Select(uid=>(long)uid.Id).DefaultIfEmpty(1).Min();
                complete=older.Count<=batch.Length;
            }
            else if(before is <=1)complete=true;
        }
        var emails=new List<StoredInboxEmail>();
        if(selected.Count>0)
        {
            var summaries=await folder.FetchAsync(selected,MessageSummaryItems.UniqueId|MessageSummaryItems.Flags|MessageSummaryItems.InternalDate,token);
            foreach(var summary in summaries)
            {
                MimeMessage message;
                try { message=await folder.GetMessageAsync(summary.UniqueId,token); }
                catch(MessageNotFoundException){ continue; }
                emails.Add(new(0,companyId,mailboxId,role,folder.UidValidity,summary.UniqueId.Id,
                    Content(message),summary.InternalDate??message.Date,summary.Flags?.HasFlag(MessageFlags.Seen)??false,
                    role=="sent"?"sent":"received"));
            }
        }
        await repository.StoreBatchAsync(companyId,mailboxId,role,folder.UidValidity,emails,high,before,complete,lease,token);

        if(role=="sent")
        {
            foreach(var email in await repository.PendingSentCopiesAsync(companyId,mailboxId,token))
            {
                var c=email.Content;
                var matches=await folder.SearchAsync(SearchQuery.HeaderContains("Message-ID",c.MessageId!),token);
                UniqueId? copy=null;
                foreach(var candidate in matches)
                {
                    var existing=await folder.GetMessageAsync(candidate,token);
                    if(string.Equals(existing.MessageId,c.MessageId,StringComparison.Ordinal)){copy=candidate;break;}
                }
                if(copy is null)
                {
                    var message=new MimeMessage { MessageId=c.MessageId!,InReplyTo=c.InReplyTo,Date=email.ReceivedAt,Subject=c.Subject,Body=new TextPart("plain"){Text=c.Body} };
                    message.From.AddRange(InternetAddressList.Parse(c.From));
                    foreach(var address in c.To)message.To.Add(MailboxAddress.Parse(address));
                    foreach(var address in c.Cc)message.Cc.Add(MailboxAddress.Parse(address));
                    foreach(var reference in c.References)message.References.Add(reference);
                    copy=await folder.AppendAsync(message,MessageFlags.Seen,token);
                }
                if(copy is UniqueId uid)
                    await repository.StoreBatchAsync(companyId,mailboxId,role,folder.UidValidity,
                        [email with { ProviderUid=uid.Id,UidValidity=folder.UidValidity }],high,before,complete,lease,token);
            }
        }

        if(state.LastReconciledAt is null || state.LastReconciledAt<DateTimeOffset.UtcNow.AddMinutes(-5))
        {
            var ids=await folder.SearchAsync(SearchQuery.All,token);
            var flags=new List<(uint Uid,bool Seen)>();
            foreach(var chunk in ids.Chunk(200))
            {
                var summaries=await folder.FetchAsync(chunk,MessageSummaryItems.UniqueId|MessageSummaryItems.Flags,token);
                flags.AddRange(summaries.Select(s=>(s.UniqueId.Id,s.Flags?.HasFlag(MessageFlags.Seen)??false)));
            }
            await repository.ReconcileAsync(companyId,mailboxId,role,folder.UidValidity,flags,token);
        }
        return complete;
    }

    internal static InboxEmailContent Content(MimeMessage message)
    {
        var failure=MailboxInboxService.ClassifyDeliveryFailure(message);
        var body=message.TextBody??MailboxInboxService.StripHtml(message.HtmlBody);
        return new(message.MessageId,message.InReplyTo,message.References.ToArray(),message.From.ToString(),
            message.To.Mailboxes.Select(m=>m.Address).ToArray(),message.Cc.Mailboxes.Select(m=>m.Address).ToArray(),
            message.Subject??"(No subject)",body,message.HtmlBody,body[..Math.Min(body.Length,240)],message.Attachments.Any(),
            failure.IsDeliveryFailure,failure.FailedRecipient,failure.Reason,failure.IsPermanent);
    }
}
