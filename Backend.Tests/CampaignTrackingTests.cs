using Backend.Services;

namespace Backend.Tests;

public sealed class CampaignTrackingTests
{
    [Fact]
    public void Link_tracking_only_considers_real_non_unsubscribe_links()
    {
        Assert.False(CampaignTracking.HasTrackableLinks("<p>No links here.</p>"));
        Assert.False(CampaignTracking.HasTrackableLinks(
            "<a href=\"https://api.example.test/api/unsubscribe/?token=abc\">Unsubscribe</a>"));
        Assert.True(CampaignTracking.HasTrackableLinks(
            "<a href=\"https://example.test/book\">Book a call</a>"));
    }

    [Fact]
    public void Internal_preview_removes_open_tracking_and_restores_links()
    {
        var token=Guid.Parse("11111111-2222-3333-4444-555555555555");
        var original="<p>Hello <a href=\"https://example.test/book?slot=1\">Book</a></p>";
        var tracked=CampaignTracking.Apply(original,token,"https://tracking.example.test",true,true);

        var preview=CampaignTracking.ForInternalPreview(tracked);

        Assert.DoesNotContain("campaign-tracking/open",preview,StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("campaign-tracking/click",preview,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("href=\"https://example.test/book?slot=1\"",preview,StringComparison.Ordinal);
        Assert.Contains("<p>Hello",preview,StringComparison.Ordinal);
    }}
