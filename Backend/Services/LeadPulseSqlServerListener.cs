using Backend.Contracts;
using Backend.Data;
using Backend.Hubs;
using Microsoft.AspNetCore.SignalR;
using Microsoft.Data.SqlClient;

namespace Backend.Services;

public sealed class LeadPulseSqlServerListener(SqlConnectionFactory factory,IServiceScopeFactory scopeFactory,IHubContext<LeadPulseHub,ILeadPulseClient> hub,ILogger<LeadPulseSqlServerListener> logger):BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken token)
    {
        while(!token.IsCancellationRequested){try{await PollAsync(token);}catch(OperationCanceledException) when(token.IsCancellationRequested){break;}catch(Exception ex){logger.LogWarning(ex,"LeadPulse SQL Server event poll failed; retrying.");}await Task.Delay(TimeSpan.FromSeconds(1),token);}
    }
    private async Task PollAsync(CancellationToken token)
    {
        const string sql="""
        UPDATE TOP (50) lead_management.realtime_events WITH (READPAST,UPDLOCK,ROWLOCK)
        SET processed_at=SYSUTCDATETIME()
        OUTPUT inserted.id,inserted.event_type,inserted.record_id
        WHERE processed_at IS NULL;
        """;
        await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);await using var r=await cmd.ExecuteReaderAsync(token);var events=new List<(long Id,string Type,long RecordId)>();while(await r.ReadAsync(token))events.Add((r.GetInt64(0),r.GetString(1),r.GetInt64(2)));await r.CloseAsync();
        foreach(var e in events){await using var scope=scopeFactory.CreateAsyncScope();if(e.Type=="ProspectCreated"){var repo=scope.ServiceProvider.GetRequiredService<ProspectsRepository>();var record=await repo.GetByIdAsync(e.RecordId,token);if(record is not null)await hub.Clients.Group(LeadPulseHub.ProspectsGroup).ProspectCreated(new($"sql:{e.Id}",e.Type,DateTimeOffset.UtcNow,e.RecordId,record));}else{var repo=scope.ServiceProvider.GetRequiredService<LiveFeedRepository>();var record=await repo.GetByIdAsync(e.RecordId,token);if(record is null)continue;var msg=new LeadPulseEvent<LiveFeedResponse>($"sql:{e.Id}",e.Type,DateTimeOffset.UtcNow,e.RecordId,record);if(e.Type=="LiveFeedRecordCreated")await hub.Clients.Group(LeadPulseHub.LiveFeedGroup).LiveFeedRecordCreated(msg);else await hub.Clients.Group(LeadPulseHub.LiveFeedGroup).LiveFeedRecordUpdated(msg);}}
    }
}
