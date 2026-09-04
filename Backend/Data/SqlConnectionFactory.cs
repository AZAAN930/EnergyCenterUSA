using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class SqlConnectionFactory(string connectionString)
{
    public SqlConnection CreateConnection() => new(connectionString);
}
