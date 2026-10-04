using Backend.Contracts;
using Backend.Services;

namespace Backend.Tests;

public sealed class ProspectEmailTemplateTests
{
    [Fact]
    public void Merge_replaces_prospect_columns_case_insensitively()
    {
        var prospect = new ProspectResponse(
            123, "EC-123", "Ada Energy", "Solar", "555-0100", "ada@example.com",
            "1 Main St", "https://example.com", "43215", "Queued",
            DateTimeOffset.UtcNow, DateTimeOffset.UtcNow, null, null, null, null, null);

        var result = ProspectEmailTemplate.Merge(
            "Hi {{ Company Name }} — {{display ID}} / {{type}} / {{email}} / {{zip code}}",
            prospect);

        Assert.Equal("Hi Ada Energy — EC-123 / Solar / ada@example.com / 43215", result);
    }

    [Fact]
    public void Merge_preserves_unknown_variables()
    {
        var prospect = new ProspectResponse(
            123, "EC-123", "Ada Energy", "Solar", null, "ada@example.com",
            null, null, null, "Queued", DateTimeOffset.UtcNow, DateTimeOffset.UtcNow,
            null, null, null, null, null);

        Assert.Equal("Hi {{custom field}}", ProspectEmailTemplate.Merge("Hi {{custom field}}", prospect));
    }
}
