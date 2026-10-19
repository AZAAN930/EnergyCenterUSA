using System.Security.Cryptography;
using Backend.Contracts;
using Backend.Data;
using MailKit.Security;

namespace Backend.Services;

public sealed class MailboxTestWorker(
    IServiceScopeFactory scopeFactory,IConfiguration configuration,ILogger<MailboxTestWorker> logger) : BackgroundService
{
    private DateTimeOffset nextRetentionRun=DateTimeOffset.MinValue;
    protected override async Task ExecuteAsync(CancellationToken token)
    {
        while(!token.IsCancellationRequested)
        {
            try
            {
                await using var scope=scopeFactory.CreateAsyncScope();
                var repository=scope.ServiceProvider.GetRequiredService<MailboxTestRepository>();
                if(DateTimeOffset.UtcNow>=nextRetentionRun){await repository.ClearExpiredTrackingAsync(token);nextRetentionRun=DateTimeOffset.UtcNow.AddDays(1);}
                var claim=await repository.ClaimAsync(token);
                if(claim is null){await Task.Delay(TimeSpan.FromSeconds(2),token);continue;}
                await ProcessAsync(scope.ServiceProvider,repository,claim,token);
            }
            catch(OperationCanceledException) when(token.IsCancellationRequested){break;}
            catch(Exception exception){logger.LogError(exception,"Mailbox delivery test worker failed; pending messages remain retryable.");await Task.Delay(TimeSpan.FromSeconds(2),token);}
        }
    }

    private async Task ProcessAsync(IServiceProvider services,MailboxTestRepository repository,MailboxTestClaim claim,CancellationToken token)
    {
        var delivery=await repository.GetDeliveryAsync(claim,token);
        if(delivery is null){await repository.MarkFailedAsync(claim,"The mailbox is no longer available.",token);return;}
        try
        {
            var mailbox=await services.GetRequiredService<ConnectedMailboxRepository>().GetConnectionSettingsAsync(delivery.CompanyId,delivery.MailboxId,token);
            if(mailbox is null){await repository.MarkFailedAsync(claim,"The mailbox is no longer connected.",token);return;}
            var baseUrl=(configuration["CampaignTracking:PublicBaseUrl"]??configuration["Unsubscribe:ServiceBaseUrl"]??string.Empty).TrimEnd('/');
            if(string.IsNullOrWhiteSpace(baseUrl))throw new InvalidOperationException("CampaignTracking:PublicBaseUrl is not configured.");
            var html=MailboxTestEmail.Html(delivery.Body,delivery.TrackedUrl,delivery.LinkLabel,delivery.TrackingToken,baseUrl);
            var providerId=await services.GetRequiredService<MailboxInboxService>().SendAsync(mailbox,new SendMailboxMessageRequest([delivery.Recipient],null,delivery.Subject,delivery.Body,null,html),token);
            await repository.MarkSentAsync(claim,providerId,token);
        }
        catch(OperationCanceledException) when(token.IsCancellationRequested){throw;}
        catch(Exception exception) when(exception is AuthenticationException or CryptographicException or IOException or System.Net.Sockets.SocketException or SslHandshakeException)
        {await repository.MarkFailedAsync(claim,$"Delivery failed ({exception.GetType().Name}).",token);logger.LogWarning("Mailbox test message {MessageId} failed with {ErrorType}.",delivery.MessageId,exception.GetType().Name);}
        catch(Exception exception)
        {await repository.MarkFailedAsync(claim,$"Delivery failed ({exception.GetType().Name}).",token);logger.LogWarning("Mailbox test message {MessageId} failed with {ErrorType}.",delivery.MessageId,exception.GetType().Name);}
    }
}
