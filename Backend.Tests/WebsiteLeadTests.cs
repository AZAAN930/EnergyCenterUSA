using Backend.Contracts;
using Backend.Controllers;
using Backend.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Tests;

public sealed class WebsiteLeadTests
{
    [Theory]
    [InlineData("person@example.com",true)]
    [InlineData(" person@example.com ",true)]
    [InlineData("Name <person@example.com>",false)]
    [InlineData("person@example.com\r\nBcc:other@example.com",false)]
    [InlineData("bad",false)]
    public void Intake_rejects_invalid_addresses(string email,bool valid)
    {
        Assert.Equal(valid,WebsiteLeadValidation.Intake(new(email,"load-to-cash-guide",Guid.NewGuid(),null)));
    }
    [Theory]
    [InlineData("https://example.com",true)]
    [InlineData("https://example.com/",false)]
    [InlineData("http://example.com",false)]
    [InlineData("https://secret@example.com",false)]
    [InlineData("https://example.com/path",false)]
    public void Website_connection_requires_an_exact_secure_origin(string origin,bool valid)=>Assert.Equal(valid,WebsiteLeadValidation.HttpsUrl(origin,true));
    [Fact]
    public void Intake_does_not_accept_missing_reference_or_unbounded_campaign_fields()
    {
        Assert.False(WebsiteLeadValidation.Intake(new("one@example.com","guide",Guid.Empty,null)));
        Assert.False(WebsiteLeadValidation.Intake(new("one@example.com","../secret",Guid.NewGuid(),null)));
        Assert.False(WebsiteLeadValidation.Intake(new("one@example.com","guide",Guid.NewGuid(),new(){["utm_source"]=new('x',101)})));
        Assert.False(WebsiteLeadValidation.Intake(new("one@example.com","guide",Guid.NewGuid(),new(){["company_id"]="other"})));
    }
    [Fact]
    public void Only_super_admin_can_change_company_module_access()
    {
        var attribute=Assert.Single(typeof(WebsiteAccessController).GetCustomAttributes(typeof(AuthorizeAttribute),true).Cast<AuthorizeAttribute>());
        Assert.Equal("super_admin",attribute.Roles);
        Assert.NotNull(typeof(WebsiteResourceIntakeController).GetCustomAttributes(typeof(RequestSizeLimitAttribute),true).SingleOrDefault());
    }
}
