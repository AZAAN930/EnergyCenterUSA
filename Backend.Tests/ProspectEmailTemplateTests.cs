using Backend.Contracts;
using Backend.Services;
using System.Net;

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
    public void Merge_replaces_mailbox_sender_variables()
    {
        var prospect = new ProspectResponse(
            123, "EC-123", "Ada Energy", "Solar", null, "ada@example.com",
            null, null, null, "Queued", DateTimeOffset.UtcNow, DateTimeOffset.UtcNow,
            null, null, null, null, null);

        Assert.Equal("Best, Azaan Adams / Azaan Adams",
            ProspectEmailTemplate.Merge("Best, {{senderName}} / {{sender}}",prospect,"Azaan Adams"));
    }

    [Fact]
    public void RenderHtml_preserves_every_line_and_blank_line_exactly()
    {
        const string body = "Hi Madni,\n\nFirst paragraph.\n\n\nSecond <paragraph>.\n\nBest,\nAzaan";
        var html = ProspectEmailTemplate.RenderHtml(
            body,
            "https://api.example.com/open/token.gif");
        var renderedBody = html[(html.IndexOf('>') + 1)..html.IndexOf("</div>", StringComparison.Ordinal)];

        Assert.Contains("white-space:pre-wrap", html);
        Assert.Equal(body, WebUtility.HtmlDecode(renderedBody));
        Assert.DoesNotContain("<p", html);
    }

    [Fact]
    public void Email_content_removes_escaped_span_markup_from_html_and_plain_text()
    {
        const string stored = "<p>Hi Sample Prospect,</p>&lt;span style=&quot;font-family: inherit;&quot;&gt;Message&lt;/span&gt;";

        var html = ProspectEmailTemplate.CleanHtml(stored);
        var plain = ProspectEmailTemplate.ToPlainText(html);

        Assert.DoesNotContain("span", html, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("span", plain, StringComparison.OrdinalIgnoreCase);
        Assert.Equal("Hi Sample Prospect,\nMessage", plain);
    }
}
