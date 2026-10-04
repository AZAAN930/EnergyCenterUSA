using Backend.Controllers;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Tests;

public sealed class ProspectsControllerRouteTests
{
    [Fact]
    public void Overview_route_matches_the_frontend_request()
    {
        var controllerRoute = Assert.Single(
            typeof(ProspectsController).GetCustomAttributes(typeof(RouteAttribute), true)
                .Cast<RouteAttribute>());
        var actionRoute = Assert.Single(
            typeof(ProspectsController).GetMethod(nameof(ProspectsController.GetOverview))!
                .GetCustomAttributes(typeof(HttpGetAttribute), true)
                .Cast<HttpGetAttribute>());

        Assert.Equal("api/prospects", controllerRoute.Template);
        Assert.Equal("overview", actionRoute.Template);
    }

    [Fact]
    public void Email_open_tracking_route_is_public()
    {
        var method = typeof(ProspectEmailController).GetMethod(nameof(ProspectEmailController.TrackEmailOpen))!;
        var route = Assert.Single(method.GetCustomAttributes(typeof(HttpGetAttribute), true).Cast<HttpGetAttribute>());

        Assert.Equal("email-open/{token:guid}.gif", route.Template);
        Assert.NotEmpty(method.GetCustomAttributes(typeof(AllowAnonymousAttribute), true));
    }
}
