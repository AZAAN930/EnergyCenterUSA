using Backend.Contracts;

namespace Backend.Hubs;

public interface ILeadPulseClient
{
    Task ProspectCreated(LeadPulseEvent<ProspectResponse> message);
    Task ProspectUpdated(LeadPulseEvent<ProspectResponse> message);
    Task NotificationCreated(LeadPulseEvent<NotificationResponse> message);
    Task LiveFeedRecordCreated(LeadPulseEvent<LiveFeedResponse> message);
    Task LiveFeedRecordUpdated(LeadPulseEvent<LiveFeedResponse> message);
    Task LeadSearchJobProgress(LeadSearchJobProgressEvent message);
}
