using System.Net.Http.Headers;
using System.Text.Json;
using Backend.Contracts;

namespace Backend.Services;

public sealed class MailpoolHealthClient(HttpClient http, IConfiguration configuration, ILogger<MailpoolHealthClient> logger)
{
    private readonly bool enabled = configuration.GetValue<bool?>("Mailpool:Enabled") ?? false;
    private readonly string baseUrl = (configuration["Mailpool:BaseUrl"] ?? "https://app.mailpool.io/v1/api").TrimEnd('/');
    private readonly string apiKey = configuration["Mailpool:ApiKey"] ?? "";

    public async Task<ControlHubDashboardResponse> EnrichAsync(ControlHubDashboardResponse dashboard, CancellationToken token)
    {
        if (!enabled || string.IsNullOrWhiteSpace(apiKey))
        {
            logger.LogWarning("Mailpool health is disabled or its API key is missing.");
            return dashboard;
        }

        var localDomains = dashboard.Mailboxes.Select(mailbox => EmailDomain(mailbox.Email)).Where(domain => domain.Length > 0).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        var mailboxDocumentTask = TryGetAsync("mailboxes?page=1&limit=100", "mailbox list", token);
        var domainTasks = localDomains.Select(domain => TryGetAsync($"domains/info?domain={Uri.EscapeDataString(domain)}", $"domain {domain}", token)).ToArray();
        await Task.WhenAll(domainTasks.Append(mailboxDocumentTask));

        var mailboxDocument = await mailboxDocumentTask;
        var mailboxHealth = mailboxDocument is null ? new Dictionary<string, RemoteMailbox>(StringComparer.OrdinalIgnoreCase) : ParseMailboxes(mailboxDocument);
        var enrichedMailboxes = dashboard.Mailboxes.Select(mailbox =>
        {
            if (!mailboxHealth.TryGetValue(mailbox.Email, out var remote))
                return mailbox with { Health = "warning", ProviderStatus = "Mailpool data unavailable" };
            return mailbox with
            {
                Health = remote.Health,
                ProviderStatus = remote.Status,
                WarmupStatus = remote.Warmup,
                DeliverabilityScore = remote.Score,
                LastSync = DateTimeOffset.UtcNow
            };
        }).ToArray();
        var agenciesByDomain = enrichedMailboxes
            .Select(mailbox => (Domain: EmailDomain(mailbox.Email), mailbox.Agency))
            .Where(item => item.Domain.Length > 0)
            .GroupBy(item => item.Domain, StringComparer.OrdinalIgnoreCase)
            .ToDictionary(group => group.Key, group => group.Select(item => item.Agency).Distinct(StringComparer.OrdinalIgnoreCase).Order().ToArray(), StringComparer.OrdinalIgnoreCase);
        var domains = domainTasks.Select((task,index) => task.Result is null ? null : ParseDomain(task.Result, localDomains[index], agenciesByDomain)).OfType<ControlHubDomainHealthResponse>().ToArray();
        logger.LogInformation("Mailpool health loaded for {MailboxCount} mailboxes and {DomainCount} domains.", mailboxHealth.Count, domains.Length);
        return dashboard with { Mailboxes = enrichedMailboxes, Domains = domains };
    }

    private async Task<JsonDocument?> TryGetAsync(string resource, string label, CancellationToken token)
    {
        try { return await GetAsync(resource, token); }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException or JsonException)
        {
            logger.LogWarning(error, "Mailpool {Label} health request failed.", label);
            return null;
        }
    }

    private async Task<JsonDocument> GetAsync(string resource, CancellationToken token)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, $"{baseUrl}/{resource}");
        request.Headers.TryAddWithoutValidation("X-Api-Authorization", apiKey);
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, token);
        response.EnsureSuccessStatusCode();
        await using var stream = await response.Content.ReadAsStreamAsync(token);
        return await JsonDocument.ParseAsync(stream, cancellationToken: token);
    }

    private static Dictionary<string, RemoteMailbox> ParseMailboxes(JsonDocument document)
    {
        using (document)
        {
            var result = new Dictionary<string, RemoteMailbox>(StringComparer.OrdinalIgnoreCase);
            foreach (var item in Items(document.RootElement, "mailboxes"))
            {
                var email = Text(item, "email", "email_address", "emailAddress", "address");
                if (string.IsNullOrWhiteSpace(email)) continue;
                var status = Text(item, "status", "state", "mailbox_status") ?? "unknown";
                var warmup = Text(item, "warmup_status", "warmupStatus", "warmup", "warm_up_status");
                var score = Number(item, "deliverability_score", "deliverabilityScore", "health_score", "healthScore", "score");
                result[email] = new RemoteMailbox(Health(status, score), status, warmup, score);
            }
            return result;
        }
    }

    private static ControlHubDomainHealthResponse ParseDomain(JsonDocument document, string requestedDomain, IReadOnlyDictionary<string,string[]> agencies)
    {
        using (document)
        {
            var item = SingleItem(document.RootElement);
            var domain = Text(item, "domain", "domain_name", "domainName", "name") ?? requestedDomain;
            var status = Text(item, "status", "state", "domain_status") ?? "unknown";
            var score = Number(item, "deliverability_score", "deliverabilityScore", "health_score", "healthScore", "score");
            return new ControlHubDomainHealthResponse(domain, Health(status, score), status,
                Check(item,"spf","spf_status","spfStatus"), Check(item,"dkim","dkim_status","dkimStatus"), Check(item,"dmarc","dmarc_status","dmarcStatus"),
                score, DateTimeOffset.UtcNow, agencies.TryGetValue(domain,out var names)?names:[]);
        }
    }

    private static JsonElement SingleItem(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Object) return root;
        foreach (var name in new[] { "data", "domain", "result", "record" })
            if (Try(root,name,out var value) && value.ValueKind == JsonValueKind.Object) return value;
        return root;
    }

    private static IEnumerable<JsonElement> Items(JsonElement root, string resource)
    {
        if (root.ValueKind == JsonValueKind.Array) return root.EnumerateArray().ToArray();
        foreach (var name in new[] { resource, "data", "items", "results", "records" })
            if (Try(root,name,out var value))
            {
                if (value.ValueKind == JsonValueKind.Array) return value.EnumerateArray().ToArray();
                if (value.ValueKind == JsonValueKind.Object && Try(value,resource,out var nested) && nested.ValueKind == JsonValueKind.Array) return nested.EnumerateArray().ToArray();
            }
        return [];
    }

    private static string Check(JsonElement item, params string[] names)
    {
        var value = Value(item,names);
        if (value is null) return "unknown";
        if (value.Value.ValueKind is JsonValueKind.True or JsonValueKind.False) return value.Value.GetBoolean()?"pass":"fail";
        return value.Value.ToString().ToLowerInvariant();
    }
    private static string? Text(JsonElement item, params string[] names) => Value(item,names) is { } value && value.ValueKind is not(JsonValueKind.Null or JsonValueKind.Undefined) ? value.ToString() : null;
    private static int? Number(JsonElement item, params string[] names)
    {
        var value=Value(item,names); if(value is null)return null;
        if(value.Value.ValueKind==JsonValueKind.Number&&value.Value.TryGetInt32(out var number))return number;
        return int.TryParse(value.Value.ToString(),out number)?number:null;
    }
    private static JsonElement? Value(JsonElement item, params string[] names)
    {
        foreach(var name in names) if(Try(item,name,out var value)) return value;
        return null;
    }
    private static bool Try(JsonElement item,string name,out JsonElement value)
    {
        if(item.ValueKind==JsonValueKind.Object)foreach(var property in item.EnumerateObject())if(property.Name.Equals(name,StringComparison.OrdinalIgnoreCase)){value=property.Value;return true;}
        value=default;return false;
    }
    private static string Health(string status,int? score)
    {
        if(score is >=80)return "healthy"; if(score is >=55)return "warning"; if(score is not null)return "critical";
        var normalized=status.ToLowerInvariant();
        if(normalized.Contains("fail")||normalized.Contains("error")||normalized.Contains("suspend")||normalized.Contains("disable")||normalized.Contains("blacklist"))return "critical";
        if(normalized.Contains("pending")||normalized.Contains("warm")||normalized.Contains("process")||normalized.Contains("warn"))return "warning";
        return normalized.Contains("active")||normalized.Contains("ready")||normalized.Contains("verified")||normalized.Contains("healthy")||normalized.Contains("complete")?"healthy":"warning";
    }
    private static string EmailDomain(string email){var at=email.LastIndexOf('@');return at>=0&&at<email.Length-1?email[(at+1)..].ToLowerInvariant():"";}
    private sealed record RemoteMailbox(string Health,string Status,string? Warmup,int? Score);
}
