using Backend.Controllers;
using Backend.Security;
using System.Security.Claims;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Tests;

public sealed class TenantAdministrationTests
{
    [Fact]
    public void Context_response_uses_assigned_module_claims_for_frontend_visibility()
    {
        var companyId = Guid.NewGuid();
        var userId = Guid.NewGuid();
        var accessor = new TestTenantContext(
            companyId,
            userId,
            "company_admin",
            permissions: new HashSet<string>(
                ["prospects.read", "offers.approve", "company.settings.read"]));

        var controller = new TenantContextController(accessor)
        {
            ControllerContext = new ControllerContext
            {
                HttpContext = new DefaultHttpContext
                {
                    User = new ClaimsPrincipal(new ClaimsIdentity(
                    [
                        new Claim("module", "prospects"),
                        new Claim("module", "settings"),
                        new Claim("module", "settings_account")
                    ], "test"))
                }
            }
        };
        var result = Assert.IsType<OkObjectResult>(controller.Get().Result);
        var response = Assert.IsType<Backend.Contracts.TenantContextResponse>(result.Value);

        Assert.Equal(companyId, response.CompanyId);
        Assert.Equal(userId, response.UserId);
        Assert.Equal("company_admin", response.Role);
        Assert.Equal(["prospects", "settings", "settings_account"], response.Modules);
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
