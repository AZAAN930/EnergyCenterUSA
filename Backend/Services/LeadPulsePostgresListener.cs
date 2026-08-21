using System.Collections.Concurrent;
using System.Text.Json;
using Backend.Contracts;
using Backend.Data;
using Backend.Hubs;
using Microsoft.AspNetCore.SignalR;
using Npgsql;

namespace Backend.Services;

public sealed class LeadPulsePostgresListener(
    NpgsqlDataSource dataSource,
    IServiceScopeFactory scopeFactory,
    IHubContext<LeadPulseHub, ILeadPulseClient> hub,
    ILogger<LeadPulsePostgresListener> logger) : BackgroundService
{
    private const string ProspectChannel = "lead_management_prospect_created";
    private const string LiveFeedChannel = "lead_management_live_feed_changed";
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true
    };

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        var reconnectAttempt = 0;
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                await ListenAsync(stoppingToken);
                reconnectAttempt = 0;
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
            {
                break;
            }
            catch (Exception exception)
            {
                reconnectAttempt++;
                var delaySeconds = Math.Min(30, Math.Pow(2, Math.Min(reconnectAttempt - 1, 5)));
                logger.LogWarning(
                    exception,
                    "LeadPulse PostgreSQL listener disconnected. Reconnecting in {DelaySeconds} seconds.",
                    delaySeconds);
                await Task.Delay(TimeSpan.FromSeconds(delaySeconds), stoppingToken);
            }
        }
    }

    private async Task ListenAsync(CancellationToken cancellationToken)
    {
        await using var connection = await dataSource.OpenConnectionAsync(cancellationToken);
        var notifications = new ConcurrentQueue<DatabaseNotification>();
        connection.Notification += (_, args) =>
            notifications.Enqueue(new DatabaseNotification(args.Channel, args.Payload));

        await using (var command = connection.CreateCommand())
        {
            command.CommandText = $"LISTEN {ProspectChannel}; LISTEN {LiveFeedChannel};";
            await command.ExecuteNonQueryAsync(cancellationToken);
        }

        logger.LogInformation(
            "LeadPulse PostgreSQL listener connected to prospect and Live Feed channels.");

        while (!cancellationToken.IsCancellationRequested)
        {
            await connection.WaitAsync(cancellationToken);
            while (notifications.TryDequeue(out var notification))
                await ProcessNotificationAsync(notification, cancellationToken);
        }
    }

    private async Task ProcessNotificationAsync(
        DatabaseNotification notification,
        CancellationToken cancellationToken)
    {
        DatabaseEvent? databaseEvent;
        try
        {
            databaseEvent = JsonSerializer.Deserialize<DatabaseEvent>(notification.Payload, JsonOptions);
        }
        catch (JsonException exception)
        {
            logger.LogWarning(exception, "LeadPulse ignored an invalid database notification payload.");
            return;
        }

        if (databaseEvent is null
            || databaseEvent.RecordId < 1
            || string.IsNullOrWhiteSpace(databaseEvent.EventId))
        {
            logger.LogWarning("LeadPulse ignored an incomplete database notification.");
            return;
        }

        await using var scope = scopeFactory.CreateAsyncScope();
        if (notification.Channel == ProspectChannel)
        {
            var repository = scope.ServiceProvider.GetRequiredService<ProspectsRepository>();
            var record = await repository.GetByIdAsync(databaseEvent.RecordId, cancellationToken);
            if (record is null) return;

            var message = new LeadPulseEvent<ProspectResponse>(
                databaseEvent.EventId,
                "ProspectCreated",
                DateTimeOffset.UtcNow,
                databaseEvent.RecordId,
                record);
            await hub.Clients.Group(LeadPulseHub.ProspectsGroup).ProspectCreated(message);
            logger.LogDebug("LeadPulse broadcast ProspectCreated for record {RecordId}.", record.Id);
            return;
        }

        if (notification.Channel != LiveFeedChannel) return;
        var liveFeedRepository = scope.ServiceProvider.GetRequiredService<LiveFeedRepository>();
        var liveFeedRecord = await liveFeedRepository.GetByIdAsync(
            databaseEvent.RecordId,
            cancellationToken);
        if (liveFeedRecord is null) return;

        var eventType = databaseEvent.EventType == "LiveFeedRecordCreated"
            ? "LiveFeedRecordCreated"
            : "LiveFeedRecordUpdated";
        var liveFeedMessage = new LeadPulseEvent<LiveFeedResponse>(
            databaseEvent.EventId,
            eventType,
            DateTimeOffset.UtcNow,
            databaseEvent.RecordId,
            liveFeedRecord);
        if (eventType == "LiveFeedRecordCreated")
            await hub.Clients.Group(LeadPulseHub.LiveFeedGroup).LiveFeedRecordCreated(liveFeedMessage);
        else
            await hub.Clients.Group(LeadPulseHub.LiveFeedGroup).LiveFeedRecordUpdated(liveFeedMessage);
        logger.LogDebug("LeadPulse broadcast {EventType} for record {RecordId}.", eventType, liveFeedRecord.Id);
    }

    private sealed record DatabaseNotification(string Channel, string Payload);
    private sealed record DatabaseEvent(string EventId, string? EventType, long RecordId);
}
