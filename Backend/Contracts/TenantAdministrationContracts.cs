namespace Backend.Contracts;

public sealed record CompanySummaryResponse(
    Guid Id,
    string Name,
    string Slug,
    string Status,
    int ActiveMembers,
    DateTimeOffset CreatedAt);

public sealed record CreateCompanyRequest(string Name, string Slug);

public sealed record UpdateCompanyRequest(string Status);

public sealed record TenantCompanyOptionResponse(Guid Id, string Name, string Slug, string? Role);

public sealed record TenantContextResponse(
    Guid CompanyId,
    string CompanyName,
    string CompanySlug,
    Guid UserId,
    bool IsSuperAdmin,
    string? Role,
    string[] Permissions,
    string[] Modules,
    string? LogoDataUrl,
    string Theme);

public sealed record UpdateAgencySettingsRequest(string Name, string? LogoDataUrl, string Theme);
