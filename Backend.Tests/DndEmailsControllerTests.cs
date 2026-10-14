using System.Reflection;
using Backend.Controllers;
using Microsoft.AspNetCore.Authorization;

namespace Backend.Tests;

public sealed class DndEmailsControllerTests
{
    [Fact]
    public void Dnd_routes_require_the_dedicated_dnd_module()
    {
        var authorize = Assert.Single(
            typeof(DndEmailsController)
                .GetCustomAttributes(typeof(AuthorizeAttribute), true)
                .Cast<AuthorizeAttribute>());

        Assert.Equal("module:dnd", authorize.Policy);
    }

    [Fact]
    public void User_management_accepts_the_dedicated_dnd_module()
    {
        Assert.Contains("dnd", ReadModuleSet<WorkspaceUsersController>("AllowedModules"));
        Assert.Contains("dnd", ReadModuleSet<ControlHubController>("AllowedUserModules"));
        Assert.Contains("campaigns", ReadModuleSet<ControlHubController>("AllowedUserModules"));
        Assert.Contains("overview", ReadModuleSet<WorkspaceUsersController>("AllowedModules"));
        Assert.Contains("overview", ReadModuleSet<ControlHubController>("AllowedUserModules"));
        Assert.Contains("inbox", ReadModuleSet<WorkspaceUsersController>("AllowedModules"));
        Assert.Contains("inbox", ReadModuleSet<ControlHubController>("AllowedUserModules"));
    }

    private static HashSet<string> ReadModuleSet<TController>(string fieldName)
    {
        var field = typeof(TController).GetField(fieldName, BindingFlags.NonPublic | BindingFlags.Static);
        return Assert.IsType<HashSet<string>>(field?.GetValue(null));
    }
}
