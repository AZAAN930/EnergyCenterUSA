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
}
