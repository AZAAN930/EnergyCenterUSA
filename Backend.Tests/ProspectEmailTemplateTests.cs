using Backend.Contracts;
using Backend.Services;
using System.Text.RegularExpressions;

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

    [Fact]
    public void RenderHtml_preserves_paragraphs_and_signature_line_breaks()
    {
        var html = ProspectEmailTemplate.RenderHtml(
            "Hi Madni,\n\nFirst paragraph.\n\nSecond paragraph.\n\nBest,\nAzaan",
            "https://api.example.com/open/token.gif");

        Assert.Equal(4, Regex.Matches(html, "<p ").Count);
        Assert.Contains("Best,<br>Azaan", html);
        Assert.Contains("margin:0 0 16px", html);
    }
}
