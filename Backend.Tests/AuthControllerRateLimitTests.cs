using System.Reflection;
using Backend.Controllers;
using Microsoft.AspNetCore.RateLimiting;

namespace Backend.Tests;

public sealed class AuthControllerRateLimitTests
{
    [Theory]
    [InlineData(nameof(AuthController.Login), "login")]
    [InlineData(nameof(AuthController.Refresh), "session-refresh")]
    [InlineData(nameof(AuthController.CompleteTemporaryPassword), "password-setup")]
    public void Authentication_endpoints_use_independent_rate_limit_buckets(
        string methodName,
        string expectedPolicy)
    {
        var method=typeof(AuthController).GetMethod(methodName,BindingFlags.Instance|BindingFlags.Public);
        var attribute=Assert.IsType<EnableRateLimitingAttribute>(
            method?.GetCustomAttribute(typeof(EnableRateLimitingAttribute)));

        Assert.Equal(expectedPolicy,attribute.PolicyName);
    }
}
