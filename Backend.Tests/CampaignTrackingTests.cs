using Backend.Services;
using System.Net;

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
    }

    [Fact]
    public void Immediate_google_image_request_is_machine_generated()
    {
        var sent=DateTimeOffset.Parse("2026-10-16T16:11:10Z");

        var result=CampaignOpenClassifier.Classify(
            sent,sent.AddSeconds(4),IPAddress.Parse("66.249.92.203"),"Mozilla/5.0",0);

        Assert.Equal(CampaignOpenClassification.Machine,result.Classification);
        Assert.Equal("google_image_request_too_quickly",result.Reason);
    }

    [Fact]
    public void Immediate_unknown_request_stays_uncertain()
    {
        var sent=DateTimeOffset.Parse("2026-10-16T16:11:10Z");

        var result=CampaignOpenClassifier.Classify(
            sent,sent.AddSeconds(10),IPAddress.Parse("203.0.113.10"),"Mozilla/5.0",0);

        Assert.Equal(CampaignOpenClassification.Uncertain,result.Classification);
    }

    [Fact]
    public void Later_normal_request_is_accepted()
    {
        var sent=DateTimeOffset.Parse("2026-10-16T16:11:10Z");

        var result=CampaignOpenClassifier.Classify(
            sent,sent.AddMinutes(2),IPAddress.Parse("203.0.113.10"),"Mozilla/5.0",0);

        Assert.True(result.IsAccepted);
    }

    [Fact]
    public void Rapid_requests_for_different_messages_are_machine_generated()
    {
        var sent=DateTimeOffset.Parse("2026-10-16T16:11:10Z");

        var result=CampaignOpenClassifier.Classify(
            sent,sent.AddMinutes(2),IPAddress.Parse("203.0.113.10"),"Mozilla/5.0",1);

        Assert.Equal(CampaignOpenClassification.Machine,result.Classification);
        Assert.Equal("rapid_batch_pattern",result.Reason);
    }

    [Fact]
    public void First_google_image_request_after_thirty_seconds_is_accepted()
    {
        var sent=DateTimeOffset.Parse("2026-10-16T16:11:10Z");

        var result=CampaignOpenClassifier.Classify(
            sent,sent.AddSeconds(31),IPAddress.Parse("142.250.32.98"),
            "Mozilla/5.0 (via ggpht.com GoogleImageProxy)",0);

        Assert.True(result.IsAccepted);
        Assert.Equal("google_image_request_after_delay",result.Reason);
    }

    [Fact]
    public void Other_machine_scanners_stay_excluded_after_thirty_seconds()
    {
        var sent=DateTimeOffset.Parse("2026-10-16T16:11:10Z");

        var result=CampaignOpenClassifier.Classify(
            sent,sent.AddMinutes(2),IPAddress.Parse("203.0.113.10"),"Proofpoint scanner",0);

        Assert.Equal(CampaignOpenClassification.Machine,result.Classification);
    }
}
