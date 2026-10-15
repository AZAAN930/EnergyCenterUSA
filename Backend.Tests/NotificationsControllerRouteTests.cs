using Backend.Controllers;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Tests;

public sealed class NotificationsControllerRouteTests
{
    [Fact]
    public void Notification_routes_match_the_frontend_contract()
    {
        var controllerRoute=Assert.Single(typeof(NotificationsController)
            .GetCustomAttributes(typeof(RouteAttribute),true).Cast<RouteAttribute>());
        Assert.Equal("api/notifications",controllerRoute.Template);

        var authorization=Assert.Single(typeof(NotificationsController)
            .GetCustomAttributes(typeof(AuthorizeAttribute),true).Cast<AuthorizeAttribute>());
        Assert.Equal("active-session",authorization.Policy);

        var readRoute=Assert.Single(typeof(NotificationsController)
            .GetMethod(nameof(NotificationsController.MarkRead))!
            .GetCustomAttributes(typeof(HttpPostAttribute),true).Cast<HttpPostAttribute>());
        Assert.Equal("{id:long}/read",readRoute.Template);

        var readAllRoute=Assert.Single(typeof(NotificationsController)
            .GetMethod(nameof(NotificationsController.MarkAllRead))!
            .GetCustomAttributes(typeof(HttpPostAttribute),true).Cast<HttpPostAttribute>());
        Assert.Equal("read-all",readAllRoute.Template);
    }
}
