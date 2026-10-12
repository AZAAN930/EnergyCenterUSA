using System.Text.RegularExpressions;

namespace Backend.Services;

public static partial class CampaignTracking
{
    [GeneratedRegex("href\\s*=\\s*([\\\"'])(?<url>https?://[^\\\"']+)\\1", RegexOptions.IgnoreCase, matchTimeoutMilliseconds: 1000)]
    private static partial Regex HrefPattern();

    [GeneratedRegex("<img\\b[^>]*\\bsrc\\s*=\\s*([\\\"'])(?:https?://[^\\\"']*)?/api/campaign-tracking/open/[0-9a-f-]+[^\\\"']*\\1[^>]*>", RegexOptions.IgnoreCase, matchTimeoutMilliseconds: 1000)]
    private static partial Regex OpenPixelPattern();

    public static bool HasTrackableLinks(string html) =>
        HrefPattern().Matches(html).Cast<Match>().Any(match => !IsUnsubscribeUrl(match.Groups["url"].Value));

    public static string Apply(string html, Guid token, string baseUrl, bool trackOpens, bool trackLinks)
    {
        var result=html;
        if(trackLinks)
        {
            result=HrefPattern().Replace(result, match =>
            {
                var url=match.Groups["url"].Value;
                if(IsUnsubscribeUrl(url))return match.Value;
                var encoded=Uri.EscapeDataString(url);
                return match.Value.Replace(url,$"{baseUrl.TrimEnd('/')}/api/campaign-tracking/click/{token:D}?url={encoded}",StringComparison.Ordinal);
            });
        }
        if(trackOpens)
            result+=$"<img src=\"{baseUrl.TrimEnd('/')}/api/campaign-tracking/open/{token:D}\" width=\"1\" height=\"1\" alt=\"\" style=\"display:none\" />";
        return result;
    }

    public static string ForInternalPreview(string html)
    {
        var result=OpenPixelPattern().Replace(html,string.Empty);
        return HrefPattern().Replace(result,match =>
        {
            var tracked=match.Groups["url"].Value;
            if(!Uri.TryCreate(tracked,UriKind.Absolute,out var uri)
                || !uri.AbsolutePath.Contains("/api/campaign-tracking/click/",StringComparison.OrdinalIgnoreCase))
                return match.Value;
            var query=Microsoft.AspNetCore.WebUtilities.QueryHelpers.ParseQuery(uri.Query);
            var original=query["url"].FirstOrDefault();
            if(string.IsNullOrWhiteSpace(original)
                || !Uri.TryCreate(original,UriKind.Absolute,out var target)
                || target.Scheme is not ("http" or "https"))
                return match.Value;
            return match.Value.Replace(tracked,target.ToString(),StringComparison.Ordinal);
        });
    }
    private static bool IsUnsubscribeUrl(string url) =>
        url.Contains("/api/unsubscribe/",StringComparison.OrdinalIgnoreCase)
        || url.Contains("unsubscribe",StringComparison.OrdinalIgnoreCase);
}
