using Xunit;

namespace Backend.Tests;

public sealed class SqlServerFactAttribute : FactAttribute
{
    public const string ConnectionStringEnvironmentVariable = "ECUSA_TEST_CONNECTION_STRING";

    public SqlServerFactAttribute()
    {
        if (string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable(ConnectionStringEnvironmentVariable)))
            Skip = $"Set {ConnectionStringEnvironmentVariable} to an already-migrated disposable SQL Server test database.";
    }
}
