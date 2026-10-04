using Backend.Contracts;

namespace Backend.Services;

public static class ProspectEmailTemplate
{
    public static string Merge(string template, ProspectResponse prospect)
    {
        var values = new Dictionary<string, string?>(StringComparer.OrdinalIgnoreCase)
        {
            ["id"] = prospect.DisplayId,
            ["displayId"] = prospect.DisplayId,
            ["name"] = prospect.Name,
            ["type"] = prospect.Type,
            ["phone"] = prospect.Phone,
            ["email"] = prospect.Email,
            ["address"] = prospect.Address,
            ["website"] = prospect.Website,
            ["zipcode"] = prospect.Zipcode
        };

        foreach (var (name, value) in values)
            template = template.Replace($"{{{{{name}}}}}", value ?? string.Empty, StringComparison.OrdinalIgnoreCase);
        return template;
    }
}
