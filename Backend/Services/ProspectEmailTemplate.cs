using Backend.Contracts;
using System.Net;
using System.Text.Encodings.Web;
using System.Text.RegularExpressions;

namespace Backend.Services;

public static class ProspectEmailTemplate
{
    private static readonly Regex EscapedSpanTag = new(
        @"&lt;\s*/?\s*span\b.*?&gt;",
        RegexOptions.IgnoreCase | RegexOptions.Singleline,
        TimeSpan.FromSeconds(1));

    public static string Merge(string template, ProspectResponse prospect, string? senderName=null)
    {
        var values = new Dictionary<string, string?>(StringComparer.OrdinalIgnoreCase)
        {
            ["id"] = prospect.DisplayId,
            ["displayId"] = prospect.DisplayId,
            ["prospect"] = prospect.Name,
            ["prospectName"] = prospect.Name,
            ["company"] = prospect.Name,
            ["companyName"] = prospect.Name,
            ["name"] = prospect.Name,
            ["type"] = prospect.Type,
            ["phone"] = prospect.Phone,
            ["email"] = prospect.Email,
            ["address"] = prospect.Address,
            ["location"] = prospect.Address,
            ["website"] = prospect.Website,
            ["zipcode"] = prospect.Zipcode,
            ["status"] = prospect.Status,
            ["sender"] = senderName,
            ["senderName"] = senderName
        };

        foreach (var field in prospect.CustomFields ?? new Dictionary<string, string>())
            values.TryAdd(Normalize(field.Key), field.Value);

        return Regex.Replace(
            template,
            @"\{\{\s*(?<key>[^{}]+?)\s*\}\}",
            match => values.TryGetValue(Normalize(match.Groups["key"].Value), out var value)
                ? value ?? string.Empty
                : match.Value,
            RegexOptions.IgnoreCase,
            TimeSpan.FromSeconds(1));
    }

    private static string Normalize(string key) =>
        string.Concat(key.Where(char.IsLetterOrDigit));

    public static string CleanHtml(string html) => EscapedSpanTag.Replace(html, string.Empty);

    public static string ToPlainText(string html)
    {
        var clean = CleanHtml(html)
            .Replace("\\r\\n", "\\n", StringComparison.Ordinal);
        clean = Regex.Replace(clean, @"<br\s*/?>", "\n", RegexOptions.IgnoreCase, TimeSpan.FromSeconds(1));
        clean = Regex.Replace(clean, @"</(?:p|div|li)\s*>", "\n", RegexOptions.IgnoreCase, TimeSpan.FromSeconds(1));
        clean = Regex.Replace(clean, @"<[^>]+>", string.Empty, RegexOptions.Singleline, TimeSpan.FromSeconds(1));
        clean = WebUtility.HtmlDecode(clean);
        return Regex.Replace(clean, @"\n{3,}", "\n\n", RegexOptions.None, TimeSpan.FromSeconds(1)).Trim();
    }

    public static string RenderHtml(string body, string trackingUrl)
    {
        return $"<div style=\"font-family:Arial,sans-serif;font-size:14px;line-height:1.6;color:#202124;white-space:pre-wrap\">{HtmlEncoder.Default.Encode(body)}</div>"
            + $"<img src=\"{WebUtility.HtmlEncode(trackingUrl)}\" width=\"1\" height=\"1\" alt=\"\" style=\"display:block;width:1px;height:1px;border:0\">";
    }
}
