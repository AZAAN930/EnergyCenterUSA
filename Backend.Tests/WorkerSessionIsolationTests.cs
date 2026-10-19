using System.Reflection;
using Backend.Controllers;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;

namespace Backend.Tests;

public sealed class WorkerSessionIsolationTests
{
    [Fact]
    public void Worker_login_has_a_dedicated_protected_route()
    {
        var method = typeof(AuthController).GetMethod(nameof(AuthController.WorkerLogin));

        Assert.NotNull(method);
        Assert.Equal(
            "worker-login",
            method!.GetCustomAttribute<HttpPostAttribute>()?.Template);
        Assert.NotNull(method.GetCustomAttribute<AllowAnonymousAttribute>());
        Assert.Equal(
            "session-refresh",
            method.GetCustomAttribute<EnableRateLimitingAttribute>()?.PolicyName);
        Assert.DoesNotContain(
            method.GetParameters(),
            parameter => parameter.GetCustomAttribute<FromHeaderAttribute>()?.Name == "X-Worker-Key");
    }

    [Fact]
    public void Session_migration_defines_interactive_and_worker_types()
    {
        var sql = ReadRepositoryFile("Backend", "Database", "036_worker_auth_sessions.sql");

        Assert.Contains("session_type", sql, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("'interactive'", sql, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("'worker'", sql, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("CK_refresh_sessions_session_type", sql, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Session_repository_revokes_only_the_matching_session_type()
    {
        var source = ReadRepositoryFile("Backend", "Data", "AuthSessionRepository.cs");

        Assert.Contains("session_type=@sessionType", source, StringComparison.Ordinal);
        Assert.Contains("worker?\"worker\":\"interactive\"", source, StringComparison.Ordinal);
        Assert.Contains("id<>@id AND session_type=@sessionType", source, StringComparison.Ordinal);
    }

    private static string ReadRepositoryFile(params string[] path)
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null && !File.Exists(Path.Combine(directory.FullName, "Backend.sln"))
               && !Directory.Exists(Path.Combine(directory.FullName, ".git")))
            directory = directory.Parent;
        Assert.NotNull(directory);
        return File.ReadAllText(Path.Combine([directory!.FullName, .. path]));
    }
}
