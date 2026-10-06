using System.Text.RegularExpressions;

namespace Backend.Services;

public static partial class CampaignTracking
{
    [GeneratedRegex("href\\s*=\\s*([\\\"'])(?<url>https?://[^\\\"']+)\\1", RegexOptions.IgnoreCase, matchTimeoutMilliseconds: 1000)]
    private static partial Regex HrefPattern();

    public static string Apply(string html, Guid token, string baseUrl, bool trackOpens, bool trackLinks)
    {
        var result=html;
        if(trackLinks)
        {
            result=HrefPattern().Replace(result, match =>
            {
                var url=match.Groups["url"].Value;
                if(url.Contains("/api/unsubscribe/",StringComparison.OrdinalIgnoreCase)
                    || url.Contains("unsubscribe",StringComparison.OrdinalIgnoreCase))return match.Value;
                var encoded=Uri.EscapeDataString(url);
                return match.Value.Replace(url,$"{baseUrl.TrimEnd('/')}/api/campaign-tracking/click/{token:D}?url={encoded}",StringComparison.Ordinal);
            });
        }
        if(trackOpens)
            result+=$"<img src=\"{baseUrl.TrimEnd('/')}/api/campaign-tracking/open/{token:D}\" width=\"1\" height=\"1\" alt=\"\" style=\"display:none\" />";
        return result;
    }
}
