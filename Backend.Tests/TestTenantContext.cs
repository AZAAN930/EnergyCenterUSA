using Backend.Security;

namespace Backend.Tests;

internal sealed class TestTenantContext(
    Guid companyId,
    Guid? userId=null,
    string role="company_admin",
    bool isSuperAdmin=false,
    IReadOnlySet<string>? permissions=null) : ITenantContextAccessor
{
    public TenantContext Current { get; }=new(
        companyId,"Test Company","test-company",userId??Guid.NewGuid(),isSuperAdmin,role,
        permissions ?? new HashSet<string>());
    TenantContext? ITenantContextAccessor.Current=>Current;
    public TenantContext RequireCurrent()=>Current;
}
