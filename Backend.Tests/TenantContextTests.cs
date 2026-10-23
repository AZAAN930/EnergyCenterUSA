using System.Security.Claims;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging.Abstractions;

namespace Backend.Tests;

public sealed class TenantContextResolverTests
{
    [Fact]
    public async Task Active_membership_resolves_selected_company_and_permissions()
    {
        var userId = Guid.NewGuid();
        var companyId = Guid.NewGuid();
        var access = new StubAccessReader
        {
            Identity = new(true, false),
            Companies = [new(companyId, "Acme", "acme", true, "agent", "active")],
            Permissions = ["prospects.read"]
        };

        var result = await new TenantContextResolver(access).ResolveAsync(
            Principal(userId), companyId, CancellationToken.None);

        Assert.NotNull(result.Context);
        Assert.Equal(companyId, result.Context.CompanyId);
        Assert.Equal(userId, result.Context.UserId);
        Assert.Equal("agent", result.Context.CompanyRole);
        Assert.True(result.Context.HasPermission("prospects.read"));
        Assert.False(result.Context.IsSuperAdmin);
    }

    [Fact]
    public async Task Missing_selector_fails_when_more_than_one_company_is_available()
    {
        var access = new StubAccessReader
        {
            Identity = new(true, false),
            Companies =
            [
                new(Guid.NewGuid(), "A", "a", true, "viewer", "active"),
                new(Guid.NewGuid(), "B", "b", true, "viewer", "active")
            ]
        };

        var result = await new TenantContextResolver(access).ResolveAsync(
            Principal(Guid.NewGuid()), null, CancellationToken.None);

        Assert.Null(result.Context);
        Assert.Equal(TenantResolutionFailure.CompanyRequired, result.Failure);
    }

    [Fact]
    public async Task Suspended_membership_is_rejected()
    {
        var companyId = Guid.NewGuid();
        var access = new StubAccessReader
        {
            Identity = new(true, false),
            Companies = [new(companyId, "Acme", "acme", true, "agent", "suspended")]
        };

        var result = await new TenantContextResolver(access).ResolveAsync(
            Principal(Guid.NewGuid()), companyId, CancellationToken.None);

        Assert.Equal(TenantResolutionFailure.MembershipInactive, result.Failure);
    }

    [Fact]
    public async Task Database_verified_super_admin_receives_platform_permissions()
    {
        var companyId = Guid.NewGuid();
        var access = new StubAccessReader
        {
            Identity = new(true, true),
            Companies = [new(companyId, "Acme", "acme", true, null, null)],
            Permissions = ["members.manage"]
        };

        var result = await new TenantContextResolver(access).ResolveAsync(
            Principal(Guid.NewGuid()), companyId, CancellationToken.None);

        Assert.NotNull(result.Context);
        Assert.True(result.Context.IsSuperAdmin);
        Assert.True(result.Context.HasPermission("anything.platform"));
    }

    private static ClaimsPrincipal Principal(Guid userId) => new(
        new ClaimsIdentity([new Claim(ClaimTypes.NameIdentifier, userId.ToString())], "test"));

    private sealed class StubAccessReader : ITenantAccessReader
    {
        public TenantIdentityAccess? Identity { get; init; }
        public IReadOnlyList<TenantCompanyAccess> Companies { get; init; } = [];
        public IReadOnlyList<string> Permissions { get; init; } = [];

        public Task<TenantIdentityAccess?> GetIdentityAsync(Guid userId, CancellationToken token) =>
            Task.FromResult(Identity);

        public Task<IReadOnlyList<TenantCompanyAccess>> GetCompaniesAsync(
            Guid userId, bool isSuperAdmin, Guid? selectedCompanyId, CancellationToken token) =>
            Task.FromResult(Companies);

        public Task<IReadOnlyList<string>> GetPermissionsAsync(
            string? companyRole, bool isSuperAdmin, CancellationToken token) =>
            Task.FromResult(Permissions);
    }
}

public sealed class TenantContextMiddlewareTests
{
    [Fact]
    public async Task Invalid_company_header_is_rejected_before_resolution()
    {
        var nextCalled = false;
        var middleware = new TenantContextMiddleware(
            _ => { nextCalled = true; return Task.CompletedTask; },
            NullLogger<TenantContextMiddleware>.Instance);
        var context = AuthenticatedContext();
        context.Request.Headers[TenantContextMiddleware.CompanyHeader] = "not-a-guid";

        await middleware.InvokeAsync(context, new StubResolver(), new TenantContextAccessor());

        Assert.Equal(StatusCodes.Status400BadRequest, context.Response.StatusCode);
        Assert.False(nextCalled);
    }

    [Fact]
    public async Task Verified_context_is_available_only_during_the_request()
    {
        var accessor = new TenantContextAccessor();
        var expected = new TenantContext(
            Guid.NewGuid(), "Acme", "acme", Guid.NewGuid(), false, "viewer",
            new HashSet<string>(StringComparer.Ordinal));
        TenantContext? observed = null;
        var middleware = new TenantContextMiddleware(
            _ => { observed = accessor.Current; return Task.CompletedTask; },
            NullLogger<TenantContextMiddleware>.Instance);

        await middleware.InvokeAsync(
            AuthenticatedContext(),
            new StubResolver(TenantResolution.Success(expected)),
            accessor);

        Assert.Same(expected, observed);
        Assert.Null(accessor.Current);
    }

    [Fact]
    public async Task Tenant_neutral_endpoint_bypasses_resolution()
    {
        var nextCalled = false;
        var context = AuthenticatedContext();
        context.SetEndpoint(new Endpoint(
            _ => Task.CompletedTask,
            new EndpointMetadataCollection(new TenantNeutralAttribute()),
            "neutral"));
        var middleware = new TenantContextMiddleware(
            _ => { nextCalled = true; return Task.CompletedTask; },
            NullLogger<TenantContextMiddleware>.Instance);

        await middleware.InvokeAsync(context, new StubResolver(), new TenantContextAccessor());

        Assert.True(nextCalled);
    }

    [Fact]
    public async Task Database_verified_context_replaces_stale_super_admin_claim()
    {
        var context = AuthenticatedContext();
        ((ClaimsIdentity)context.User.Identity!).AddClaim(
            new Claim(ClaimTypes.Role, "super_admin"));
        var verified = new TenantContext(
            Guid.NewGuid(), "Acme", "acme", Guid.NewGuid(), false, "viewer",
            new HashSet<string>(["prospects.read"], StringComparer.Ordinal));
        var middleware = new TenantContextMiddleware(
            _ => Task.CompletedTask,
            NullLogger<TenantContextMiddleware>.Instance);

        await middleware.InvokeAsync(
            context,
            new StubResolver(TenantResolution.Success(verified)),
            new TenantContextAccessor());

        Assert.False(context.User.IsInRole("super_admin"));
        Assert.Equal(verified.CompanyId.ToString(),
            context.User.FindFirstValue("tenant_company_id"));
        Assert.True(context.User.HasClaim("tenant_permission", "prospects.read"));
    }

    [Theory]
    [InlineData("viewer",false)]
    [InlineData("agent",false)]
    [InlineData("manager",true)]
    [InlineData("company_admin",true)]
    public void Owner_scope_matches_company_hierarchy(string role,bool companyWide)
    {
        var userId=Guid.NewGuid();
        var tenant=new TenantContext(Guid.NewGuid(),"Acme","acme",userId,false,role,new HashSet<string>());
        Assert.Equal(companyWide?null:userId,tenant.OwnerUserIdFilter);
    }

    private static DefaultHttpContext AuthenticatedContext()
    {
        var context = new DefaultHttpContext();
        context.User = new ClaimsPrincipal(new ClaimsIdentity(
            [new Claim(ClaimTypes.NameIdentifier, Guid.NewGuid().ToString())], "test"));
        context.Response.Body = new MemoryStream();
        return context;
    }

    private sealed class StubResolver(TenantResolution? resolution = null) : ITenantContextResolver
    {
        public Task<TenantResolution> ResolveAsync(
            ClaimsPrincipal principal, Guid? selectedCompanyId, CancellationToken token) =>
            Task.FromResult(resolution
                ?? TenantResolution.Failed(TenantResolutionFailure.CompanyRequired));
    }

}
