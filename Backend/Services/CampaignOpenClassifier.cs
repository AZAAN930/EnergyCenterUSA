using System.Net;

namespace Backend.Services;

public enum CampaignOpenClassification { Accepted, Machine, Uncertain }

public readonly record struct CampaignOpenDecision(
    CampaignOpenClassification Classification,
    string Reason)
{
    public bool IsAccepted => Classification == CampaignOpenClassification.Accepted;
    public string DatabaseValue => Classification.ToString().ToLowerInvariant();
}

public static class CampaignOpenClassifier
{
    private static readonly string[] MachineUserAgentMarkers =
    [
        "Applebot", "Barracuda", "Mimecast", "Proofpoint",
        "Microsoft Office Existence Discovery", "SafeLinks", "URLScan", "SpamAssassin"
    ];

    public static CampaignOpenDecision Classify(
        DateTimeOffset sentAt,
        DateTimeOffset requestedAt,
        IPAddress? address,
        string userAgent,
        int recentMessagesFromAddress)
    {
        if (userAgent.Contains("GoogleImageProxy",StringComparison.OrdinalIgnoreCase)
            || IsGoogleImageInfrastructure(address))
            return requestedAt-sentAt < TimeSpan.FromSeconds(30)
                ? new(CampaignOpenClassification.Machine,"google_image_request_too_quickly")
                : new(CampaignOpenClassification.Accepted,"google_image_request_after_delay");
        if (MachineUserAgentMarkers.Any(marker => userAgent.Contains(marker,StringComparison.OrdinalIgnoreCase)))
            return new(CampaignOpenClassification.Machine,"machine_user_agent");
        if (recentMessagesFromAddress > 0)
            return new(CampaignOpenClassification.Machine,"rapid_batch_pattern");
        if (requestedAt-sentAt < TimeSpan.FromSeconds(30))
            return new(CampaignOpenClassification.Uncertain,"opened_too_quickly");
        return new(CampaignOpenClassification.Accepted,"human_likely");
    }

    private static bool IsGoogleImageInfrastructure(IPAddress? address)
    {
        if (address?.IsIPv4MappedToIPv6 == true) address=address.MapToIPv4();
        if (address?.AddressFamily != System.Net.Sockets.AddressFamily.InterNetwork) return false;
        var bytes=address.GetAddressBytes();
        return bytes[0]==66 && bytes[1]==249 && bytes[2] is >=64 and <=95;
    }
}
