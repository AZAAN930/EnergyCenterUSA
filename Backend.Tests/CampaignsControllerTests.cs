using Backend.Contracts;
using Backend.Controllers;
using Backend.Data;
using Backend.Security;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;

namespace Backend.Tests;

public sealed class CampaignsControllerTests
{
    [Fact]
    public void Routes_match_the_campaign_audience_api()
    {
        var controllerRoute = Assert.Single(
            typeof(CampaignsController).GetCustomAttributes(typeof(RouteAttribute), true)
                .Cast<RouteAttribute>());
        var optionsRoute = Assert.Single(
            typeof(CampaignsController).GetMethod(nameof(CampaignsController.GetAudienceOptions))!
                .GetCustomAttributes(typeof(HttpGetAttribute), true)
                .Cast<HttpGetAttribute>());
        var previewRoute = Assert.Single(
            typeof(CampaignsController).GetMethod(nameof(CampaignsController.PreviewAudience))!
                .GetCustomAttributes(typeof(HttpPostAttribute), true)
                .Cast<HttpPostAttribute>());
        var createRoute = Assert.Single(
            typeof(CampaignsController).GetMethod(nameof(CampaignsController.Create))!
                .GetCustomAttributes(typeof(HttpPostAttribute), true)
                .Cast<HttpPostAttribute>());
        var getRoute = Assert.Single(typeof(CampaignsController).GetMethod(nameof(CampaignsController.Get))!
            .GetCustomAttributes(typeof(HttpGetAttribute), true).Cast<HttpGetAttribute>());
        var updateRoute = Assert.Single(typeof(CampaignsController).GetMethod(nameof(CampaignsController.Update))!
            .GetCustomAttributes(typeof(HttpPutAttribute), true).Cast<HttpPutAttribute>());
        var testRoute = Assert.Single(typeof(CampaignsController).GetMethod(nameof(CampaignsController.SendTest))!
            .GetCustomAttributes(typeof(HttpPostAttribute), true).Cast<HttpPostAttribute>());
        var launchRoute = Assert.Single(typeof(CampaignsController).GetMethod(nameof(CampaignsController.Launch))!
            .GetCustomAttributes(typeof(HttpPostAttribute), true).Cast<HttpPostAttribute>());
        var deleteRoute = Assert.Single(typeof(CampaignsController).GetMethod(nameof(CampaignsController.Delete))!
            .GetCustomAttributes(typeof(HttpDeleteAttribute), true).Cast<HttpDeleteAttribute>());

        Assert.Equal("api/campaigns", controllerRoute.Template);
        Assert.Equal("audience-options", optionsRoute.Template);
        Assert.Equal("audience-preview", previewRoute.Template);
        Assert.Null(createRoute.Template);
        Assert.Equal("{id:long}", getRoute.Template);
        Assert.Equal("{id:long}", updateRoute.Template);
        Assert.Equal("{id:long}/test", testRoute.Template);
        Assert.Equal("{id:long}/launch", launchRoute.Template);
        Assert.Equal("{id:long}", deleteRoute.Template);
    }

    [Fact]
    public void Campaign_routes_require_prospect_access_and_draft_creation_requires_update()
    {
        var controller = Assert.Single(
            typeof(CampaignsController).GetCustomAttributes(typeof(AuthorizeAttribute), true)
                .Cast<AuthorizeAttribute>());
        var create = Assert.Single(
            typeof(CampaignsController).GetMethod(nameof(CampaignsController.Create))!
                .GetCustomAttributes(typeof(AuthorizeAttribute), true)
                .Cast<AuthorizeAttribute>());
        var launch = Assert.Single(
            typeof(CampaignsController).GetMethod(nameof(CampaignsController.Launch))!
                .GetCustomAttributes(typeof(AuthorizeAttribute), true)
                .Cast<AuthorizeAttribute>());

        Assert.Equal("module:campaigns", controller.Policy);
        Assert.Equal("prospects.update", create.Policy);
        Assert.Equal("prospects.update", launch.Policy);
    }

    [Fact]
    public async Task Preview_rejects_a_category_without_a_category_name()
    {
        var result = await Controller().PreviewAudience(
            new("category"), CancellationToken.None);

        Assert.IsType<BadRequestObjectResult>(result.Result);
    }

    [Fact]
    public async Task Create_rejects_an_empty_campaign_name_before_database_access()
    {
        var result = await Controller().Create(
            new(" ", [Guid.NewGuid()], "UTC", new("all_eligible")),
            CancellationToken.None);

        Assert.IsType<BadRequestObjectResult>(result.Result);
    }

    [Fact]
    public async Task Create_rejects_an_unknown_timezone_before_database_access()
    {
        var result = await Controller().Create(
            new("Campaign", [Guid.NewGuid()], "Not/A-Time-Zone", new("all_eligible")),
            CancellationToken.None);

        Assert.IsType<BadRequestObjectResult>(result.Result);
    }

    [Fact]
    public void Daily_email_usage_has_a_stable_route()
    {
        var route=Assert.Single(
            typeof(CampaignsController).GetMethod(nameof(CampaignsController.DailyEmailUsage))!
                .GetCustomAttributes(typeof(HttpGetAttribute),true)
                .Cast<HttpGetAttribute>());

        Assert.Equal("daily-email-usage",route.Template);
    }

    [Fact]
    public async Task Update_rejects_more_than_five_emails_before_database_access()
    {
        var steps = Enumerable.Range(1, 6)
            .Select(_ => new CampaignStepRequest(0, "Subject", "<p>Body</p>", "Body"))
            .ToArray();
        var result = await Controller().Update(
            1, new("Campaign", [Guid.NewGuid()], "UTC", steps), CancellationToken.None);

        Assert.IsType<BadRequestObjectResult>(result.Result);
    }

    [Fact]
    public async Task Update_rejects_an_oversized_sequence_before_database_access()
    {
        var body=new string('a',500_001);
        var result=await Controller().Update(
            1,new("Campaign",[Guid.NewGuid()],"UTC",[new(0,"Subject",body,"Body")]),CancellationToken.None);

        Assert.IsType<BadRequestObjectResult>(result.Result);
    }

    private static CampaignsController Controller()
    {
        var tenant = new TestTenantContext(Guid.NewGuid());
        var connectionFactory = new SqlConnectionFactory("Server=invalid;Database=invalid");
        return new(
            new ProspectsRepository(
                connectionFactory,
                NullLogger<ProspectsRepository>.Instance,
                tenant),
            new CampaignsRepository(connectionFactory, tenant),
            null!,
            null!,
            new MailboxConnectionTester(),
            tenant);
    }
}
