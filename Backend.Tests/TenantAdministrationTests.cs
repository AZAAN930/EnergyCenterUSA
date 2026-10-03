using Backend.Controllers;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Tests;

public sealed class TenantAdministrationTests
{
    [Fact]
    public void Context_response_maps_verified_permissions_to_frontend_modules()
    {
        var companyId = Guid.NewGuid();
        var userId = Guid.NewGuid();
        var accessor = new TestTenantContext(
            companyId,
            userId,
            "company_admin",
            permissions: new HashSet<string>(
                ["prospects.read", "offers.approve", "company.settings.read"]));

        var result = Assert.IsType<OkObjectResult>(
            new TenantContextController(accessor).Get().Result);
        var response = Assert.IsType<Backend.Contracts.TenantContextResponse>(result.Value);

        Assert.Equal(companyId, response.CompanyId);
        Assert.Equal(userId, response.UserId);
        Assert.Equal("company_admin", response.Role);
        Assert.Equal(["prospects", "offer_approvals", "settings"], response.Modules);
    }

    [Fact]
    public void Platform_company_api_requires_super_admin_and_is_tenant_neutral()
    {
        var type = typeof(TenantAdministrationController);
        var authorization = Assert.Single(type.GetCustomAttributes(typeof(AuthorizeAttribute), true)
            .Cast<AuthorizeAttribute>());

        Assert.Equal("super_admin", authorization.Roles);
        Assert.NotEmpty(type.GetCustomAttributes(typeof(TenantNeutralAttribute), true));
    }
}
