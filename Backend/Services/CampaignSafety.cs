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
    [GeneratedRegex(@"&lt;a\s+href=&quot;(?<href>.*?)&quot;\s*&gt;",RegexOptions.IgnoreCase,matchTimeoutMilliseconds:1000)]
    private static partial Regex AnchorPattern();
    [GeneratedRegex(@"&lt;/a\s*&gt;",RegexOptions.IgnoreCase,matchTimeoutMilliseconds:1000)]
    private static partial Regex ClosingAnchorPattern();

    public static string Sanitize(string value)
    {
        var encoded=WebUtility.HtmlEncode(value.Replace("\r\n","\n").Replace('\r','\n'));
        encoded=AnchorPattern().Replace(encoded,match=>SafeAnchor(match.Groups["href"].Value));
        encoded=ClosingAnchorPattern().Replace(encoded,"</a>");
        return AllowedTagPattern().Replace(
            encoded,
            match=>match.Groups["tag"].Value.Equals("br",StringComparison.OrdinalIgnoreCase)
                ? "<br>"
                : $"<{(match.Groups["close"].Success?"/":"")}{match.Groups["tag"].Value.ToLowerInvariant()}>")
            .Replace("\n","<br>");
    }

    private static string SafeAnchor(string encodedHref)
    {
        var href=WebUtility.HtmlDecode(encodedHref);
        if(!Uri.TryCreate(href,UriKind.Absolute,out var uri)||uri.Scheme is not ("http" or "https"))return string.Empty;
        return $"<a href=\"{WebUtility.HtmlEncode(uri.AbsoluteUri)}\" target=\"_blank\" rel=\"noopener noreferrer\">";
    }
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

    public static DateTimeOffset NextOpeningAfter(DateTimeOffset due,string timeZoneId,byte sendingDays,TimeOnly start,TimeOnly end)
    {
        var zone=TimeZoneInfo.FindSystemTimeZoneById(timeZoneId);
        var nextLocalDate=DateOnly.FromDateTime(TimeZoneInfo.ConvertTime(due,zone).DateTime).AddDays(1);
        var midnight=nextLocalDate.ToDateTime(TimeOnly.MinValue,DateTimeKind.Unspecified);
        return NextAllowed(new DateTimeOffset(midnight,zone.GetUtcOffset(midnight)).ToUniversalTime(),timeZoneId,sendingDays,start,end);
    }
}

public static class CampaignStepSchedule
{
    public static DateTimeOffset Next(
        DateTimeOffset sentAt, string timeZoneId, string mode, int delayMinutes,
        int? delayMaxMinutes, TimeOnly? sendTimeStart, TimeOnly? sendTimeEnd,
        Random? random = null)
    {
        random ??= Random.Shared;
        var maximum = Math.Max(delayMinutes, delayMaxMinutes ?? delayMinutes);
        var chosenDelay = mode == "random" && maximum > delayMinutes
            ? random.Next(delayMinutes, maximum + 1)
            : delayMinutes;
        var due = sentAt.AddMinutes(chosenDelay);
        if (mode is not ("fixed_time" or "random_time") || sendTimeStart is null) return due;

        var zone = TimeZoneInfo.FindSystemTimeZoneById(timeZoneId);
        var localDue = TimeZoneInfo.ConvertTime(due, zone);
        var startSeconds = (int)sendTimeStart.Value.ToTimeSpan().TotalSeconds;
        var endSeconds = (int)(sendTimeEnd ?? sendTimeStart).Value.ToTimeSpan().TotalSeconds;
        var chosenSeconds = mode == "random_time" && endSeconds > startSeconds
            ? random.Next(startSeconds, endSeconds + 1)
            : startSeconds;
        var localCandidate = DateOnly.FromDateTime(localDue.DateTime)
            .ToDateTime(TimeOnly.FromTimeSpan(TimeSpan.FromSeconds(chosenSeconds)), DateTimeKind.Unspecified);
        if (localCandidate < localDue.DateTime) localCandidate = localCandidate.AddDays(1);
        if (zone.IsInvalidTime(localCandidate)) localCandidate = localCandidate.AddHours(1);
        return new DateTimeOffset(localCandidate, zone.GetUtcOffset(localCandidate)).ToUniversalTime();
    }
}
