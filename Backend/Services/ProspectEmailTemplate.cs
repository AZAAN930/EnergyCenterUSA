using Backend.Contracts;
using System.Net;
using System.Text.Encodings.Web;
using System.Text.RegularExpressions;

namespace Backend.Services;

public static class ProspectEmailTemplate
{
    public static string Merge(string template, ProspectResponse prospect)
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
            ["status"] = prospect.Status
        };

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

    public static string RenderHtml(string body, string trackingUrl)
    {
        var paragraphs = Regex.Split(body.Trim(), @"\r?\n\s*\r?\n")
            .Select(paragraph => string.Join(
                "<br>",
                Regex.Split(paragraph, @"\r?\n").Select(HtmlEncoder.Default.Encode)));
        return $"<div style=\"font-family:Arial,sans-serif;font-size:14px;line-height:1.6;color:#202124\">{string.Join("", paragraphs.Select(paragraph => $"<p style=\"margin:0 0 16px\">{paragraph}</p>"))}</div>"
            + $"<img src=\"{WebUtility.HtmlEncode(trackingUrl)}\" width=\"1\" height=\"1\" alt=\"\" style=\"display:block;width:1px;height:1px;border:0\">";
    }
}
