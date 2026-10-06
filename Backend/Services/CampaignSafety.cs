using System.Net;
using System.Text.RegularExpressions;

namespace Backend.Services;

public static class CampaignLimits
{
    public const int MaxAudienceSize=10_000;
    public const int MaxSteps=5;
    public const int MaxBodyCharacters=200_000;
    public const int MaxTotalSequenceCharacters=500_000;
    public const int MaxDeliveryAttempts=3;
}

public static partial class CampaignEmailHtml
{
    [GeneratedRegex(@"&lt;(?<close>/)?(?<tag>p|br|strong|b|em|i|u)(?:\s.*?)?\s*/?&gt;",RegexOptions.IgnoreCase,matchTimeoutMilliseconds:1000)]
    private static partial Regex AllowedTagPattern();

    public static string Sanitize(string value)=>AllowedTagPattern().Replace(
        WebUtility.HtmlEncode(value.Replace("\r\n","\n").Replace('\r','\n')),
        match=>match.Groups["tag"].Value.Equals("br",StringComparison.OrdinalIgnoreCase)
            ? "<br>"
            : $"<{(match.Groups["close"].Success?"/":"")}{match.Groups["tag"].Value.ToLowerInvariant()}>")
        .Replace("\n","<br>");
}

public static class CampaignSchedule
{
    public static DateTimeOffset NextAllowed(DateTimeOffset due,string timeZoneId,byte sendingDays,TimeOnly start,TimeOnly end)
    {
        var zone=TimeZoneInfo.FindSystemTimeZoneById(timeZoneId);
        var local=TimeZoneInfo.ConvertTime(due,zone);
        for(var offset=0;offset<8;offset++)
        {
            var date=DateOnly.FromDateTime(local.Date).AddDays(offset);
            var day=(int)date.DayOfWeek==0?6:(int)date.DayOfWeek-1;
            if((sendingDays&(1<<day))==0)continue;
            var candidate=date.ToDateTime(start,DateTimeKind.Unspecified);
            if(offset==0&&TimeOnly.FromDateTime(local.DateTime)>=start&&TimeOnly.FromDateTime(local.DateTime)<end)return due;
            if(offset==0&&local.DateTime>=candidate)continue;
            if(zone.IsInvalidTime(candidate))candidate=candidate.AddHours(1);
            var offsetAtCandidate=zone.GetUtcOffset(candidate);
            return new DateTimeOffset(candidate,offsetAtCandidate).ToUniversalTime();
        }
        throw new InvalidOperationException("The campaign has no valid sending day in the next week.");
    }
}
