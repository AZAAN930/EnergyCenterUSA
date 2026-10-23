using Backend.Contracts;
using Backend.Data;
using System.Security.Cryptography;
using System.Net;
using MailKit.Security;

namespace Backend.Services;

public sealed class CampaignEmailWorker(
    IServiceScopeFactory scopeFactory,
    ILogger<CampaignEmailWorker> logger,
    IConfiguration configuration,
    UnsubscribeTokenService unsubscribeTokens) : BackgroundService
{
    private static readonly TimeSpan PollInterval=TimeSpan.FromSeconds(5);
    private static readonly TimeSpan LeaseDuration=TimeSpan.FromMinutes(5);
    private const int BatchSize=1;
    private DateTimeOffset nextRetentionRun=DateTimeOffset.MinValue;

    protected override async Task ExecuteAsync(CancellationToken token)
    {
        while(!token.IsCancellationRequested)
        {
            try{await ProcessBatchAsync(token);}
            catch(OperationCanceledException) when(token.IsCancellationRequested){break;}
            catch(Exception exception){logger.LogError(exception,"Campaign email worker poll failed with {ErrorType}; due messages remain retryable.",exception.GetType().Name);}
            await Task.Delay(PollInterval,token);
        }
    }

    private async Task ProcessBatchAsync(CancellationToken token)
    {
        await using var scope=scopeFactory.CreateAsyncScope();
        var repository=scope.ServiceProvider.GetRequiredService<CampaignMessageRepository>();
        if(DateTimeOffset.UtcNow>=nextRetentionRun){await repository.ClearExpiredErrorsAsync(token);nextRetentionRun=DateTimeOffset.UtcNow.AddDays(1);}
        var claims=await repository.ClaimDueAsync(BatchSize,LeaseDuration,token);
        await Task.WhenAll(claims.Select(claim=>ProcessAsync(claim,token)));
    }

    private async Task ProcessAsync(CampaignMessageClaim claim,CancellationToken token)
    {
        await using var scope=scopeFactory.CreateAsyncScope();
        var repository=scope.ServiceProvider.GetRequiredService<CampaignMessageRepository>();
        var delivery=await repository.GetDeliveryAsync(claim,token);
        if(delivery is null)return;

        if(!string.Equals(delivery.CampaignStatus,"running",StringComparison.OrdinalIgnoreCase))
        {
            if(string.Equals(delivery.CampaignStatus,"paused",StringComparison.OrdinalIgnoreCase))await repository.ReleaseAsync(claim,token);
            else await repository.CancelAsync(claim,"cancelled","Campaign is no longer running.",token);
            return;
        }
        if(!string.Equals(delivery.EnrollmentStatus,"active",StringComparison.OrdinalIgnoreCase))
        {
            await repository.CancelAsync(claim,null,"Enrollment has already stopped.",token);
            return;
        }
        if(delivery.EmailOptedOut||delivery.IsSuppressed)
        {
            await repository.CancelAsync(claim,"unsubscribed","Recipient unsubscribed before sending.",token);
            return;
        }
        if(string.IsNullOrWhiteSpace(delivery.Email))
        {
            await repository.MarkFailedAsync(claim,"Recipient email is no longer available.",token);
            return;
        }

        MailboxConnectionSettings? mailbox;
        try
        {
            var mailboxes=scope.ServiceProvider.GetRequiredService<ConnectedMailboxRepository>();
            mailbox=await mailboxes.GetConnectionSettingsAsync(delivery.CompanyId,delivery.MailboxId,token);
        }
        catch(CryptographicException exception)
        {
            const string error="Email delivery failed (CryptographicException).";
            var retry=await repository.RetryOrFailAsync(claim,error,token);
            logger.LogError(exception,"Campaign {CampaignId} message {MessageId} mailbox {MailboxId} credential read failed; message {Outcome}.",delivery.CampaignId,claim.MessageId,delivery.MailboxId,retry?"scheduled for retry":"marked failed; campaign continuing");
            return;
        }

        if(mailbox is null)
        {
            const string error="Email delivery failed because the assigned mailbox is not connected.";
            var retry=await repository.RetryOrFailAsync(claim,error,token);
            logger.LogWarning("Campaign {CampaignId} message {MessageId} mailbox {MailboxId} is not connected; message {Outcome}.",delivery.CampaignId,claim.MessageId,delivery.MailboxId,retry?"scheduled for retry":"marked failed; campaign continuing");
            return;
        }

        try
        {
            var now=DateTimeOffset.UtcNow;
            var allowedAt=CampaignSchedule.NextAllowed(now,delivery.SendingTimezone,delivery.SendingDays,delivery.SendingStartTime,delivery.SendingEndTime);
            var immediateFirstAttempt=delivery.Position==1&&delivery.AttemptCount==1;
            if(!immediateFirstAttempt&&allowedAt>now.AddSeconds(1)){await repository.RescheduleAsync(claim,allowedAt,token);return;}
            var refreshed=await repository.GetDeliveryAsync(claim,token);
            if(refreshed is null)return;
            if(refreshed.EmailOptedOut||refreshed.IsSuppressed){await repository.CancelAsync(claim,"unsubscribed","Recipient unsubscribed before sending.",token);return;}
            if(refreshed.EnrollmentStatus!="active"||refreshed.CampaignStatus!="running"){await repository.CancelAsync(claim,null,"Campaign enrollment stopped before sending.",token);return;}
            if(string.IsNullOrWhiteSpace(refreshed.Email)){await repository.MarkFailedAsync(claim,"Recipient email is no longer available.",token);return;}
            delivery=refreshed;
            var prospect=new ProspectResponse(delivery.ProspectId,delivery.DisplayId,delivery.ProspectName,delivery.ProspectType,delivery.Phone,delivery.Email,delivery.Address,delivery.Website,delivery.Zipcode,delivery.ProspectStatus,delivery.ProspectCreatedAt,delivery.ProspectUpdatedAt,null,null,null,null,null,delivery.CustomFields);
            var subject=ProspectEmailTemplate.Merge(delivery.Subject,prospect,mailbox.SenderName).Trim();
            var html=ProspectEmailTemplate.CleanHtml(ProspectEmailTemplate.Merge(delivery.HtmlBody,prospect,mailbox.SenderName));
            var plainText=ProspectEmailTemplate.ToPlainText(html);
            var unsubscribeUrl=BuildUnsubscribeUrl(delivery.MessageId,false);
            var oneClickUrl=BuildUnsubscribeUrl(delivery.MessageId,true);
            plainText=AppendUnsubscribeText(plainText,unsubscribeUrl);
            html=AppendUnsubscribeHtml(html,unsubscribeUrl);
            var trackLinks=delivery.TrackLinks&&CampaignTracking.HasTrackableLinks(html);
            Guid? trackingToken=delivery.TrackOpens||trackLinks
                ? delivery.TrackingToken??Guid.NewGuid()
                : null;
            if(trackingToken is Guid trackingId && (delivery.TrackOpens||trackLinks))
                html=CampaignTracking.Apply(html,trackingId,TrackingBaseUrl(),delivery.TrackOpens,trackLinks);
            var sender=scope.ServiceProvider.GetRequiredService<MailboxInboxService>();
            var providerMessageId=await sender.SendAsync(mailbox,new SendMailboxMessageRequest([delivery.Email],null,subject,plainText,null,html,delivery.PreviousProviderMessageId,oneClickUrl),token);
            await repository.MarkSentAsync(claim,providerMessageId,trackingToken,subject,html,token);
            logger.LogInformation("Campaign message {MessageId} sent for campaign {CampaignId} at step {StepPosition}.",claim.MessageId,delivery.CampaignId,delivery.Position);
        }
        catch(OperationCanceledException) when(token.IsCancellationRequested){throw;}
        catch(AuthenticationException exception)
        {
            const string error="Email delivery failed (AuthenticationException).";
            var retry=await repository.RetryOrFailAsync(claim,error,token);
            logger.LogWarning(exception,"Campaign {CampaignId} message {MessageId} mailbox {MailboxId} authentication failed; message {Outcome}.",delivery.CampaignId,claim.MessageId,delivery.MailboxId,retry?"scheduled for retry":"marked failed; campaign continuing");
        }
        catch(Exception exception)
        {
            var error=$"Email delivery failed ({exception.GetType().Name}).";
            var retry=await repository.RetryOrFailAsync(claim,error,token);
            logger.LogWarning(exception,"Campaign message {MessageId} {Outcome} after attempt {AttemptCount}; error type {ErrorType}.",claim.MessageId,retry?"scheduled for retry":"marked failed; campaign continuing",delivery.AttemptCount,exception.GetType().Name);
        }
    }

    private string BuildUnsubscribeUrl(long messageId,bool oneClick)
    {
        var portal=configuration[oneClick ? "Unsubscribe:ServiceBaseUrl" : "Unsubscribe:PublicBaseUrl"]?.TrimEnd('/')
            ?? throw new InvalidOperationException("Unsubscribe:PublicBaseUrl is not configured.");
        var token=unsubscribeTokens.ForCampaignMessage(messageId);
        return oneClick
            ? $"{portal}/api/unsubscribe/one-click?token={Uri.EscapeDataString(token)}"
            : $"{portal}/?token={Uri.EscapeDataString(token)}";
    }

    private string TrackingBaseUrl()=>
        (configuration["CampaignTracking:PublicBaseUrl"]??configuration["Unsubscribe:ServiceBaseUrl"]??string.Empty).TrimEnd('/');

    private static string AppendUnsubscribeText(string body,string url) =>
        $"{body.TrimEnd()}\n\n—\nUnsubscribe: {url}";

    private static string AppendUnsubscribeHtml(string body,string url) =>
        $"{body}<p style=\"margin-top:24px;font-size:12px;color:#66736b\"><a href=\"{WebUtility.HtmlEncode(url)}\">Unsubscribe</a></p>";
}
