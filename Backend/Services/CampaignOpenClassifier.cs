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
    private static readonly TimeSpan RepeatMachineOpenDelay=TimeSpan.FromSeconds(30);
    private static readonly string[] MachineUserAgentMarkers =
    [
        "GoogleImageProxy", "Applebot", "Barracuda", "Mimecast", "Proofpoint",
        "Microsoft Office Existence Discovery", "SafeLinks", "URLScan", "SpamAssassin"
    ];

    public static CampaignOpenDecision Classify(
        DateTimeOffset sentAt,
        DateTimeOffset requestedAt,
        IPAddress? address,
        string userAgent,
        int recentMessagesFromAddress)
    {
        if (MachineUserAgentMarkers.Any(marker => userAgent.Contains(marker,StringComparison.OrdinalIgnoreCase)))
            return new(CampaignOpenClassification.Machine,"machine_user_agent");
        if (IsGoogleImageInfrastructure(address))
            return new(CampaignOpenClassification.Machine,"google_image_network");
        if (recentMessagesFromAddress > 0)
            return new(CampaignOpenClassification.Machine,"rapid_batch_pattern");
        if (requestedAt-sentAt < TimeSpan.FromSeconds(30))
            return new(CampaignOpenClassification.Uncertain,"opened_too_quickly");
        return new(CampaignOpenClassification.Accepted,"human_likely");
    }

    public static CampaignOpenDecision AcceptRepeatMachineOpen(
        CampaignOpenDecision decision,
        DateTimeOffset? previousMachineOpenAt,
        DateTimeOffset requestedAt)
        => decision.Classification==CampaignOpenClassification.Machine
           && previousMachineOpenAt<=requestedAt-RepeatMachineOpenDelay
            ? new(CampaignOpenClassification.Accepted,"repeat_machine_request")
            : decision;

    private static bool IsGoogleImageInfrastructure(IPAddress? address)
    {
        if (address?.IsIPv4MappedToIPv6 == true) address=address.MapToIPv4();
        if (address?.AddressFamily != System.Net.Sockets.AddressFamily.InterNetwork) return false;
        var bytes=address.GetAddressBytes();
        return bytes[0]==66 && bytes[1]==249 && bytes[2] is >=64 and <=95;
    }
}
