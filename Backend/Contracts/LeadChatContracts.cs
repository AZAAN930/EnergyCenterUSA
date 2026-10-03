using System.Text.Json;
using System.Text.Json.Serialization;

namespace Backend.Contracts;

public sealed record LeadChatMessageRequest(
    Guid? ConversationId,
    string ClientMessageId,
    string Message,
    JsonElement? TrustedLocationHint = null);

public sealed record LeadChatMessageResponse(
    Guid ConversationId,
    string State,
    string AssistantMessage,
    IReadOnlyList<string> MissingFields,
    LeadChatStructuredRequest? StructuredRequest,
    Guid? JobId);

public sealed record LeadChatStructuredRequest(
    int? TargetLeads,
    IReadOnlyList<string> ZipCodes,
    string? Location,
    IReadOnlyList<string> BusinessTypes,
    IReadOnlyList<string> Exclusions);

public sealed record LeadChatConversationMessageResponse(
    string Role,
    string Content,
    Guid? JobId,
    string? JobStatus,
    int? TargetLeads,
    int? DeliveredLeads);

public sealed record LeadChatConversationRecoveryResponse(
    Guid ConversationId,
    string State,
    IReadOnlyList<LeadChatConversationMessageResponse> Messages,
    IReadOnlyList<string> MissingFields,
    LeadChatStructuredRequest? StructuredRequest,
    Guid? JobId,
    DateTimeOffset CreatedAt,
    DateTimeOffset UpdatedAt,
    DateTimeOffset ExpiresAt,
    bool IsExpired);

public sealed record LeadChatConversationSummaryResponse(
    Guid ConversationId,
    string Title,
    string State,
    Guid? JobId,
    DateTimeOffset UpdatedAt);

public sealed record LeadChatJobProgressResponse(
    Guid JobId,
    string Status,
    int TargetLeads,
    int VerifiedLeads,
    int ReservedLeads,
    int DeliveredLeads,
    int SerperRequests,
    string? CurrentZip,
    int TotalZips,
    int ExhaustedZips,
    string? FailureSummary,
    DateTimeOffset CreatedAt,
    DateTimeOffset? StartedAt,
    DateTimeOffset UpdatedAt,
    DateTimeOffset? CompletedAt);

public sealed record LeadChatQuotaResponse(
    int? DailyLimit,
    int UsedToday,
    int Reserved,
    int? Remaining);

internal sealed record LeadEngineMessageRequest(
    [property: JsonPropertyName("company_id")]
    Guid CompanyId,
    [property: JsonPropertyName("conversation_id")]
    Guid? ConversationId,
    [property: JsonPropertyName("client_message_id")]
    string ClientMessageId,
    [property: JsonPropertyName("message")]
    string Message,
    [property: JsonPropertyName("trusted_location_hint")]
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    JsonElement? TrustedLocationHint,
    [property: JsonPropertyName("user_id")]
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    Guid? UserId,
    [property: JsonPropertyName("daily_prospect_limit")]
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    int? DailyProspectLimit);

internal sealed record LeadEngineMessageResponse(
    [property: JsonPropertyName("conversation_id")]
    Guid ConversationId,
    [property: JsonPropertyName("state")]
    string State,
    [property: JsonPropertyName("assistant_message")]
    string AssistantMessage,
    [property: JsonPropertyName("missing_fields")]
    IReadOnlyList<string> MissingFields,
    [property: JsonPropertyName("structured_request")]
    LeadEngineStructuredRequest? StructuredRequest,
    [property: JsonPropertyName("job_id")]
    Guid? JobId)
{
    public LeadChatMessageResponse ToContract() => new(
        ConversationId,
        State,
        AssistantMessage,
        MissingFields,
        StructuredRequest?.ToContract(),
        JobId);
}

internal sealed record LeadEngineQuotaResponse(
    [property: JsonPropertyName("daily_limit")]
    int? DailyLimit,
    [property: JsonPropertyName("used_today")]
    int UsedToday,
    [property: JsonPropertyName("reserved")]
    int Reserved,
    [property: JsonPropertyName("remaining")]
    int? Remaining)
{
    public LeadChatQuotaResponse ToContract() => new(
        DailyLimit,
        UsedToday,
        Reserved,
        Remaining);
}

internal sealed record LeadEngineStructuredRequest(
    [property: JsonPropertyName("target_leads")]
    int? TargetLeads,
    [property: JsonPropertyName("zip_codes")]
    IReadOnlyList<string> ZipCodes,
    [property: JsonPropertyName("location")]
    string? Location,
    [property: JsonPropertyName("business_types")]
    IReadOnlyList<string> BusinessTypes,
    [property: JsonPropertyName("exclusions")]
    IReadOnlyList<string> Exclusions)
{
    public LeadChatStructuredRequest ToContract() => new(
        TargetLeads,
        ZipCodes,
        Location,
        BusinessTypes,
        Exclusions);
}

internal sealed record LeadEngineConversationMessageResponse(
    [property: JsonPropertyName("role")]
    string Role,
    [property: JsonPropertyName("content")]
    string Content,
    [property: JsonPropertyName("job_id")]
    Guid? JobId,
    [property: JsonPropertyName("job_status")]
    string? JobStatus,
    [property: JsonPropertyName("target_leads")]
    int? TargetLeads,
    [property: JsonPropertyName("delivered_leads")]
    int? DeliveredLeads)
{
    public LeadChatConversationMessageResponse ToContract() =>
        new(Role, Content, JobId, JobStatus, TargetLeads, DeliveredLeads);
}

internal sealed record LeadEngineConversationRecoveryResponse(
    [property: JsonPropertyName("conversation_id")]
    Guid ConversationId,
    [property: JsonPropertyName("state")]
    string State,
    [property: JsonPropertyName("messages")]
    IReadOnlyList<LeadEngineConversationMessageResponse> Messages,
    [property: JsonPropertyName("missing_fields")]
    IReadOnlyList<string> MissingFields,
    [property: JsonPropertyName("structured_request")]
    LeadEngineStructuredRequest? StructuredRequest,
    [property: JsonPropertyName("job_id")]
    Guid? JobId,
    [property: JsonPropertyName("created_at")]
    DateTimeOffset CreatedAt,
    [property: JsonPropertyName("updated_at")]
    DateTimeOffset UpdatedAt,
    [property: JsonPropertyName("expires_at")]
    DateTimeOffset ExpiresAt,
    [property: JsonPropertyName("is_expired")]
    bool IsExpired)
{
    public LeadChatConversationRecoveryResponse ToContract() => new(
        ConversationId,
        State,
        Messages.Select(message => message.ToContract()).ToArray(),
        MissingFields,
        StructuredRequest?.ToContract(),
        JobId,
        CreatedAt,
        UpdatedAt,
        ExpiresAt,
        IsExpired);
}

internal sealed record LeadEngineConversationSummaryResponse(
    [property: JsonPropertyName("conversation_id")]
    Guid ConversationId,
    [property: JsonPropertyName("title")]
    string Title,
    [property: JsonPropertyName("state")]
    string State,
    [property: JsonPropertyName("job_id")]
    Guid? JobId,
    [property: JsonPropertyName("updated_at")]
    DateTimeOffset UpdatedAt)
{
    public LeadChatConversationSummaryResponse ToContract() => new(
        ConversationId, Title, State, JobId, UpdatedAt);
}

internal sealed record LeadEngineJobProgressResponse(
    [property: JsonPropertyName("job_id")]
    Guid JobId,
    [property: JsonPropertyName("status")]
    string Status,
    [property: JsonPropertyName("target_leads")]
    int TargetLeads,
    [property: JsonPropertyName("verified_leads")]
    int VerifiedLeads,
    [property: JsonPropertyName("reserved_leads")]
    int ReservedLeads,
    [property: JsonPropertyName("delivered_leads")]
    int DeliveredLeads,
    [property: JsonPropertyName("serper_requests")]
    int SerperRequests,
    [property: JsonPropertyName("current_zip")]
    string? CurrentZip,
    [property: JsonPropertyName("total_zips")]
    int TotalZips,
    [property: JsonPropertyName("exhausted_zips")]
    int ExhaustedZips,
    [property: JsonPropertyName("failure_summary")]
    string? FailureSummary,
    [property: JsonPropertyName("created_at")]
    DateTimeOffset CreatedAt,
    [property: JsonPropertyName("started_at")]
    DateTimeOffset? StartedAt,
    [property: JsonPropertyName("updated_at")]
    DateTimeOffset UpdatedAt,
    [property: JsonPropertyName("completed_at")]
    DateTimeOffset? CompletedAt)
{
    public LeadChatJobProgressResponse ToContract() => new(
        JobId,
        Status,
        TargetLeads,
        VerifiedLeads,
        ReservedLeads,
        DeliveredLeads,
        SerperRequests,
        CurrentZip,
        TotalZips,
        ExhaustedZips,
        FailureSummary,
        CreatedAt,
        StartedAt,
        UpdatedAt,
        CompletedAt);
}
