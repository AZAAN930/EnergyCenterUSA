using Backend.Data;

namespace Backend.Services;

public sealed class CampaignMailboxStopWorker(
    IServiceScopeFactory scopeFactory,
    ILogger<CampaignMailboxStopWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken token)
    {
        while(!token.IsCancellationRequested)
        {
            try{await ScanAsync(token);}
            catch(OperationCanceledException) when(token.IsCancellationRequested){break;}
            catch(Exception exception){logger.LogWarning("Campaign reply and bounce scan failed with {ErrorType}; the inbox cursor was not advanced.",exception.GetType().Name);}
            await Task.Delay(TimeSpan.FromSeconds(30),token);
        }
    }

    private async Task ScanAsync(CancellationToken token)
    {
        await using var scope=scopeFactory.CreateAsyncScope();
        var repository=scope.ServiceProvider.GetRequiredService<CampaignMessageRepository>();
        foreach(var scan in await repository.GetMailboxScansAsync(token))
        {
            try{await ScanMailboxAsync(scan,token);}
            catch(Exception exception) when(exception is not OperationCanceledException)
            {logger.LogWarning("Campaign inbox scan failed for mailbox {MailboxId} with {ErrorType}.",scan.MailboxId,exception.GetType().Name);}
        }
    }

    private async Task ScanMailboxAsync(CampaignMailboxScan scan,CancellationToken token)
    {
        await using var scope=scopeFactory.CreateAsyncScope();
        var repository=scope.ServiceProvider.GetRequiredService<CampaignMessageRepository>();
        var mailbox=await scope.ServiceProvider.GetRequiredService<ConnectedMailboxRepository>().GetConnectionSettingsAsync(scan.CompanyId,scan.MailboxId,token);
        if(mailbox is null)return;
        var signals=await scope.ServiceProvider.GetRequiredService<MailboxInboxService>().GetCampaignSignalsAsync(mailbox,scan.LastUid,50,token);
        foreach(var signal in signals)
        {
            var email=signal.IsBounce?signal.FailedRecipient:signal.SenderEmail;
            var prospects=await repository.FindSignalProspectsAsync(scan.CompanyId,scan.MailboxId,signal.RelatedMessageIds,email,signal.ReceivedAt,token);
            var status=signal.IsBounce?"bounced":"replied";
            var reason=signal.IsBounce?"Mailbox reported that the email bounced.":"Prospect replied to the campaign.";
            foreach(var prospectId in prospects)await repository.StopAsync(scan.CompanyId,prospectId,status,reason,token);
        }
        if(signals.Count>0)await repository.AdvanceMailboxCursorAsync(scan,signals.Max(signal=>signal.Uid),token);
    }
}
