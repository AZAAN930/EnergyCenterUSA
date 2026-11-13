using System.Data;
using Backend.Contracts;
using Backend.Data;
using Backend.Hubs;
using Microsoft.AspNetCore.SignalR;
using Microsoft.Data.SqlClient;

namespace Backend.Services;

public sealed class LeadPulseSqlServerListener(
    SqlConnectionFactory factory,
    IServiceScopeFactory scopeFactory,
    IHubContext<LeadPulseHub, ILeadPulseClient> hub,
    ILogger<LeadPulseSqlServerListener> logger) : BackgroundService
{
    private long? lastInboxEventId;
    protected override async Task ExecuteAsync(CancellationToken token)
    {
        while (!token.IsCancellationRequested)
        {
            try
            {
                await PollAsync(token);
                await PublishInboxChangesAsync(token);
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested)
            {
                break;
            }
            catch (Exception exception)
            {
                logger.LogWarning(
                    exception,
                    "LeadPulse SQL Server event poll failed; the event remains retryable.");
            }

            await Task.Delay(TimeSpan.FromSeconds(1), token);
        }
    }

    private async Task PollAsync(CancellationToken token)
    {
        for (var index = 0; index < 50; index++)
        {
            if (!await PublishNextAsync(token)) break;
        }
    }

    private async Task PublishInboxChangesAsync(CancellationToken token)
    {
        // Each backend instance observes inbox events; no SignalR backplane is required for these notifications.
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        if(lastInboxEventId is null)
        {
            await using var baseline=new SqlCommand("SELECT COALESCE(MAX(id),0) FROM lead_management.realtime_events",connection);
            lastInboxEventId=Convert.ToInt64(await baseline.ExecuteScalarAsync(token));
            return;
        }
        await using var command=new SqlCommand("""
            SELECT TOP(100) e.id,m.mailbox_id,e.company_id
            FROM lead_management.realtime_events e
            LEFT JOIN lead_management.inbox_messages m ON e.event_type='InboxChanged' AND m.company_id=e.company_id AND m.id=e.record_id
            WHERE e.id>@lastId ORDER BY e.id;
            """,connection);
        command.Parameters.AddWithValue("@lastId",lastInboxEventId.Value);
        await using var reader=await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token))
        {
            var id=reader.GetInt64(0);
            if(!reader.IsDBNull(1))await hub.Clients.Group(LeadPulseHub.InboxGroup(reader.GetGuid(2)))
                .InboxChanged(new($"sql:{id}",reader.GetGuid(1)));
            lastInboxEventId=id;
        }
    }

    private async Task<bool> PublishNextAsync(CancellationToken token)
    {
        const string selectSql = """
            SELECT TOP (1) id,event_type,record_id,company_id,owner_user_id
            FROM lead_management.realtime_events WITH (READPAST,UPDLOCK,ROWLOCK)
            WHERE processed_at IS NULL
            ORDER BY id;
            """;
        const string completeSql = """
            UPDATE lead_management.realtime_events
            SET processed_at=SYSUTCDATETIME()
            WHERE company_id=@companyId AND id=@id AND processed_at IS NULL;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(
            IsolationLevel.ReadCommitted,
            token);
        try
        {
            await using var select = new SqlCommand(selectSql, connection, transaction);
            await using var reader = await select.ExecuteReaderAsync(token);
            if (!await reader.ReadAsync(token))
            {
                await reader.CloseAsync();
                await transaction.CommitAsync(token);
                return false;
            }

            var eventId = reader.GetInt64(0);
            var eventType = reader.GetString(1);
            var recordId = reader.GetInt64(2);
            var companyId = reader.GetGuid(3);
            var ownerUserId = reader.GetGuid(4);
            await reader.CloseAsync();

            await PublishAsync(eventId, eventType, recordId, companyId, ownerUserId, token);

            await using var complete = new SqlCommand(completeSql, connection, transaction);
            complete.Parameters.AddWithValue("@id", eventId);
            complete.Parameters.AddWithValue("@companyId", companyId);
            await complete.ExecuteNonQueryAsync(token);
            await transaction.CommitAsync(token);
            return true;
        }
        catch
        {
            await transaction.RollbackAsync(CancellationToken.None);
            throw;
        }
    }

    private async Task PublishAsync(
        long eventId,
        string eventType,
        long recordId,
        Guid companyId,
        Guid ownerUserId,
        CancellationToken token)
    {
        await using var scope = scopeFactory.CreateAsyncScope();
        if(eventType=="InboxChanged")
        {
            // Broadcast independently on every instance, including events another instance has processed.
            return;
        }
        if (eventType is "ProspectCreated" or "ProspectUpdated")
        {
            var repository = scope.ServiceProvider.GetRequiredService<ProspectsRepository>();
            var record = await repository.GetByIdAsync(companyId, null, recordId, token)
                ?? throw new InvalidOperationException(
                    $"Prospect {recordId} for real-time event {eventId} was not found.");
            var client = hub.Clients.Groups(
                LeadPulseHub.ProspectsGroup(companyId), LeadPulseHub.UserGroup(companyId,ownerUserId));
            var prospectMessage = new LeadPulseEvent<ProspectResponse>(
                $"sql:{eventId}", eventType, DateTimeOffset.UtcNow, recordId, record, record.SourceJobId);
            if (eventType == "ProspectCreated")
            {
                var notificationRepository=scope.ServiceProvider.GetRequiredService<NotificationsRepository>();
                var notification=await notificationRepository.CreateProspectCreatedAsync(
                    eventId,companyId,ownerUserId,record,token);
                await client.ProspectCreated(prospectMessage);
                await client.NotificationCreated(new LeadPulseEvent<NotificationResponse>(
                    $"notification:{notification.Id}","NotificationCreated",notification.CreatedAt,
                    notification.Id,notification));
            }
            else
            {
                await client.ProspectUpdated(prospectMessage);
                if(string.Equals(record.Status,"Email Opened",StringComparison.Ordinal))
                {
                    var notificationRepository=scope.ServiceProvider.GetRequiredService<NotificationsRepository>();
                    var notification=await notificationRepository.GetCampaignEmailOpenedAsync(
                        companyId,recordId,token);
                    if(notification is not null)
                        await client.NotificationCreated(new LeadPulseEvent<NotificationResponse>(
                            $"notification:{notification.Id}","NotificationCreated",notification.CreatedAt,
                            notification.Id,notification));
                }
            }
            return;
        }

        var liveFeedRepository = scope.ServiceProvider.GetRequiredService<LiveFeedRepository>();
        var liveFeedRecord = await liveFeedRepository.GetByIdAsync(companyId, null, recordId, token)
            ?? throw new InvalidOperationException(
                $"Live Feed record {recordId} for real-time event {eventId} was not found.");
        var message = new LeadPulseEvent<LiveFeedResponse>(
            $"sql:{eventId}",
            eventType,
            DateTimeOffset.UtcNow,
            recordId,
            liveFeedRecord);
        if (eventType == "LiveFeedRecordCreated")
            await hub.Clients.Groups(LeadPulseHub.LiveFeedGroup(companyId),LeadPulseHub.UserGroup(companyId,ownerUserId)).LiveFeedRecordCreated(message);
        else
            await hub.Clients.Groups(LeadPulseHub.LiveFeedGroup(companyId),LeadPulseHub.UserGroup(companyId,ownerUserId)).LiveFeedRecordUpdated(message);
    }
}
