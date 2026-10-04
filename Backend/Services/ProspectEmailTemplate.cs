using Backend.Contracts;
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
}
