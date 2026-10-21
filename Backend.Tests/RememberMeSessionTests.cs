using Backend.Contracts;

namespace Backend.Tests;

public sealed class RememberMeSessionTests
{
    [Fact]
    public void Login_defaults_to_a_browser_session()
    {
        var request = new LoginRequest("user", "password");

        Assert.False(request.RememberMe);
    }

    [Fact]
    public void Remember_me_is_persisted_and_deployed()
    {
        var repository = ReadRepositoryFile("Backend", "Data", "AuthSessionRepository.cs");
        var controller = ReadRepositoryFile("Backend", "Controllers", "AuthController.cs");
        var runner = ReadRepositoryFile("Backend", "Data", "DatabaseMigrationRunner.cs");
        var project = ReadRepositoryFile("Backend", "Backend.csproj");
        var migration = ReadRepositoryFile("Backend", "Database", "051_remember_me_sessions.sql");

        Assert.Contains("remember_me", repository, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("rotated.RememberMe", controller, StringComparison.Ordinal);
        Assert.Contains("Expires=rememberMe?expiresAt:null", controller, StringComparison.Ordinal);
        Assert.Contains("051_remember_me_sessions.sql", runner, StringComparison.Ordinal);
        Assert.Contains("051_remember_me_sessions.sql", project, StringComparison.Ordinal);
        Assert.Contains("remember_me bit NOT NULL", migration, StringComparison.OrdinalIgnoreCase);
    }

    private static string ReadRepositoryFile(params string[] path)
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null && !Directory.Exists(Path.Combine(directory.FullName, ".git")))
            directory = directory.Parent;
        Assert.NotNull(directory);
        return File.ReadAllText(Path.Combine([directory!.FullName, .. path]));
    }
}
