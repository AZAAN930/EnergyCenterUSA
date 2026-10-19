using Backend.Services;
using Microsoft.AspNetCore.DataProtection;

namespace Backend.Tests;

public sealed class UnsubscribeFeedbackTests
{
    [Fact]
    public void Protected_campaign_token_round_trips_without_exposing_identity()
    {
        var service=new UnsubscribeTokenService(new EphemeralDataProtectionProvider());

        var encoded=service.ForCampaignMessage(42);

        Assert.DoesNotContain("42",encoded,StringComparison.Ordinal);
        Assert.True(service.TryRead(encoded,out var decoded));
        Assert.Equal("campaign",decoded.Kind);
        Assert.Equal(42,decoded.MessageId);
        Assert.Null(decoded.Email);
    }

    [Fact]
    public void Protected_email_token_round_trips_and_rejects_tampering()
    {
        var service=new UnsubscribeTokenService(new EphemeralDataProtectionProvider());
        var company=Guid.NewGuid();
        var encoded=service.ForEmail(company," Person@Example.com ");

        Assert.True(service.TryRead(encoded,out var decoded));
        Assert.Equal(company,decoded.CompanyId);
        Assert.Equal("person@example.com",decoded.Email);
        Assert.False(service.TryRead(encoded+"x",out _));
    }

    [Fact]
    public void Migration_keeps_feedback_structured_and_campaign_queryable()
    {
        var root=Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,"..","..","..",".."));
        var sql=File.ReadAllText(Path.Combine(root,"Backend","Database","048_unsubscribe_feedback.sql"));

        Assert.Contains("feedback_code varchar(40)",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("feedback_text nvarchar(500)",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("campaign_id bigint",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("IX_unsubscribe_campaign_feedback",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("never_signed_up",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("EXEC(N'ALTER TABLE lead_management.unsubscribe_emails ADD CONSTRAINT",sql,StringComparison.OrdinalIgnoreCase);
        Assert.Contains("EXEC(N'CREATE INDEX IX_unsubscribe_campaign_feedback",sql,StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Public_page_separates_unsubscribe_from_optional_feedback()
    {
        var root=Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,"..","..","..","..","Backend","wwwroot","unsubscribe"));
        var html=File.ReadAllText(Path.Combine(root,"index.html"));
        var script=File.ReadAllText(Path.Combine(root,"app.js"));

        Assert.Contains("You have been unsubscribed",script,StringComparison.Ordinal);
        Assert.Contains("Would you mind telling us why?",html,StringComparison.Ordinal);
        Assert.Contains("Your answer is optional",html,StringComparison.Ordinal);
        Assert.Contains("/api/unsubscribe/feedback",script,StringComparison.Ordinal);
        Assert.Contains("feedbackForm.hidden = !(token || mailboxTestToken)",script,StringComparison.Ordinal);
    }
}
