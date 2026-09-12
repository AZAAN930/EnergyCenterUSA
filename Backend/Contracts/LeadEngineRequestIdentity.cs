using System.Text.Json;
using System.Text.Json.Nodes;

namespace Backend.Contracts;

internal static class LeadEngineRequestIdentity
{
    public static JsonElement AddAuthenticatedUserId(JsonElement payload, Guid? userId)
    {
        if (payload.ValueKind != JsonValueKind.Object)
            return payload.Clone();

        var enriched = JsonNode.Parse(payload.GetRawText())!.AsObject();
        enriched["user_id"] = userId;
        return JsonSerializer.SerializeToElement(enriched);
    }
}
