using System.Security.Claims;
using Backend.Data;

namespace Backend.Security;

public sealed record TenantContext(
    Guid CompanyId,
    string CompanyName,
    string CompanySlug,
    Guid UserId,
    bool IsSuperAdmin,
    string? CompanyRole,
    IReadOnlySet<string> Permissions,
    string? LogoDataUrl = null,
    string Theme = "emerald")
{
    public bool HasPermission(string permission) =>
        IsSuperAdmin || Permissions.Contains(permission);

    public Guid? OwnerUserIdFilter =>
        IsSuperAdmin || CompanyRole is "company_admin" or "manager" ? null : UserId;

    public Guid? ResolveOwnerUserId(Guid? requestedOwnerUserId) =>
        OwnerUserIdFilter ?? requestedOwnerUserId;
}

public interface ITenantContextAccessor
{
    TenantContext? Current { get; }
    TenantContext RequireCurrent();
}

internal sealed class TenantContextAccessor : ITenantContextAccessor
{
    public TenantContext? Current { get; private set; }

    public TenantContext RequireCurrent() => Current
        ?? throw new InvalidOperationException("A verified tenant context is required.");

    internal void Set(TenantContext context)
    {
        if (Current is not null)
            throw new InvalidOperationException("Tenant context cannot change within a request.");
        Current = context;
    }

    internal void Clear() => Current = null;
}

internal enum TenantResolutionFailure
{
    None,
    InvalidIdentity,
    InactiveUser,
    CompanyRequired,
    CompanyNotFound,
    CompanyInactive,
    MembershipInactive
}

internal sealed record TenantResolution(
    TenantContext? Context,
    TenantResolutionFailure Failure = TenantResolutionFailure.None)
{
    public static TenantResolution Success(TenantContext context) => new(context);
    public static TenantResolution Failed(TenantResolutionFailure failure) => new(null, failure);
}

internal interface ITenantContextResolver
{
    Task<TenantResolution> ResolveAsync(
        ClaimsPrincipal principal,
        Guid? selectedCompanyId,
        CancellationToken cancellationToken);
}

internal sealed class TenantContextResolver(ITenantAccessReader access) : ITenantContextResolver
{
    public async Task<TenantResolution> ResolveAsync(
        ClaimsPrincipal principal,
        Guid? selectedCompanyId,
        CancellationToken cancellationToken)
    {
        if (!AuthenticatedUserIdentity.TryGetUserId(principal, out var userId))
            return TenantResolution.Failed(TenantResolutionFailure.InvalidIdentity);

        var identity = await access.GetIdentityAsync(userId, cancellationToken);
        if (identity is null || !identity.IsActive)
            return TenantResolution.Failed(TenantResolutionFailure.InactiveUser);

        var companies = await access.GetCompaniesAsync(
            userId,
            identity.IsSuperAdmin,
            selectedCompanyId,
            cancellationToken);
        if (companies.Count == 0)
        {
            return TenantResolution.Failed(selectedCompanyId.HasValue
                ? TenantResolutionFailure.CompanyNotFound
                : TenantResolutionFailure.CompanyRequired);
        }
        if (!selectedCompanyId.HasValue && companies.Count != 1)
            return TenantResolution.Failed(TenantResolutionFailure.CompanyRequired);

        var company = companies[0];
        if (!company.IsActive)
            return TenantResolution.Failed(TenantResolutionFailure.CompanyInactive);
        if (!identity.IsSuperAdmin
            && !string.Equals(company.MembershipStatus, "active", StringComparison.Ordinal))
            return TenantResolution.Failed(TenantResolutionFailure.MembershipInactive);

        var permissions = await access.GetPermissionsAsync(
            company.MembershipRole,
            identity.IsSuperAdmin,
            cancellationToken);
        return TenantResolution.Success(new(
            company.Id,
            company.Name,
            company.Slug,
            userId,
            identity.IsSuperAdmin,
            company.MembershipRole,
            permissions.ToHashSet(StringComparer.Ordinal),
            company.LogoDataUrl,
            company.Theme));
    }
}
