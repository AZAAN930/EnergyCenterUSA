using Backend.Contracts;
using Backend.Data;
using MailKit.Security;
using MimeKit.Utils;

namespace Backend.Services;

public sealed class WebsiteLeadWorker(IServiceScopeFactory scopes,ILogger<WebsiteLeadWorker> logger):BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        while(!stoppingToken.IsCancellationRequested)
        {
            try
            {
                await using var scope=scopes.CreateAsyncScope();
                var repository=scope.ServiceProvider.GetRequiredService<WebsiteLeadsRepository>();
                var delivery=await repository.Claim(stoppingToken);
                if(delivery is not null) await Send(scope.ServiceProvider,repository,delivery,stoppingToken);
            }
            catch(OperationCanceledException) when(stoppingToken.IsCancellationRequested){break;}
            catch(Exception e){logger.LogError("Website delivery poll failed ({ErrorType}).",e.GetType().Name);}
            await Task.Delay(TimeSpan.FromSeconds(5),stoppingToken);
        }
    }

    private async Task Send(IServiceProvider services,WebsiteLeadsRepository repository,WebsiteDelivery d,CancellationToken stoppingToken)
    {
        var accepted=false;
        try
        {
            using var timeout=CancellationTokenSource.CreateLinkedTokenSource(stoppingToken);
            timeout.CancelAfter(TimeSpan.FromSeconds(90));
            var token=timeout.Token;
            var account=await services.GetRequiredService<ConnectedMailboxRepository>().GetConnectionSettingsAsync(d.CompanyId,d.MailboxId,token);
            if(account is null){await repository.Complete(d,"failed","account_disconnected",null,stoppingToken);return;}
            if(!await repository.Enabled(d.CompanyId,token))
            {await repository.Complete(d,"queued","module_disabled",null,stoppingToken);return;}
            var messageId=MimeUtils.GenerateMessageId();
            var body=d.Body.Replace("{{download_url}}",d.DownloadUrl,StringComparison.Ordinal);
            if(!d.Body.Contains("{{download_url}}",StringComparison.Ordinal)) body+="\n\n"+d.DownloadUrl;
            var provider=await services.GetRequiredService<MailboxInboxService>().SendManualAsync(account,new SendMailboxMessageRequest([d.Email],null,d.Subject,body,null),messageId,[],()=>accepted=true,token);
            await repository.Complete(d,"sent",null,provider,stoppingToken);
        }
        catch(AuthenticationException){await repository.Complete(d,"failed","account_authentication",null,CancellationToken.None);}
        catch(System.Security.Cryptography.CryptographicException){await repository.Complete(d,"failed","account_credentials",null,CancellationToken.None);}
        catch(MailKit.Net.Smtp.SmtpCommandException e) when(!accepted)
        {await repository.Complete(d,(int)e.StatusCode is >=400 and <500 && d.Attempt<3?"queued":"failed","server_rejected",null,CancellationToken.None);}
        catch(Exception e)
        {
            // SMTP timeouts can occur after acceptance; never blindly resend an uncertain delivery.
            await repository.Complete(d,"needs_review",accepted?"accepted_not_recorded":"delivery_uncertain",null,CancellationToken.None);
            logger.LogWarning("Website request {RequestId} requires review ({ErrorType}).",d.Id,e.GetType().Name);
        }
    }
}
