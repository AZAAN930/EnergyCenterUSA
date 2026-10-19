using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class AuthRepository(SqlConnectionFactory factory, ILogger<AuthRepository> logger)
{
    public async Task<AuthUser?> GetActiveByIdAsync(Guid id, CancellationToken cancellationToken)
    {
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand("SELECT email,username,full_name,must_change_password FROM auth.users WHERE id=@id AND is_active=1", connection);
        command.Parameters.AddWithValue("@id", id);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken)) return null;
        var user = new AuthUser(id,reader.GetString(0),reader.GetString(1),reader.GetString(2),[],[],reader.GetBoolean(3));
        await reader.CloseAsync();
        return user with
        {
            Roles = await ReadCodesAsync(connection,id,true,cancellationToken),
            Modules = await ReadCodesAsync(connection,id,false,cancellationToken)
        };
    }

    public async Task<AuthUser?> VerifyCredentialsAsync(string identifier, string password, CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT TOP (1) id, email, username, full_name, password_hash, must_change_password,
                           is_active, locked_until
            FROM auth.users
            WHERE email = LOWER(LTRIM(RTRIM(@identifier)))
               OR LOWER(username) = LOWER(LTRIM(RTRIM(@identifier)));
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@identifier", identifier);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
        {
            logger.LogWarning("Login rejected: account was not found.");
            return null;
        }
        var id = reader.GetGuid(0);
        var hash = reader.GetString(4);
        if (!reader.GetBoolean(6))
        {
            logger.LogWarning("Login rejected for user {UserId}: account is inactive.", id);
            return null;
        }
        if (!reader.IsDBNull(7) && reader.GetFieldValue<DateTimeOffset>(7) > DateTimeOffset.UtcNow)
        {
            logger.LogWarning("Login rejected for user {UserId}: account is locked.", id);
            return null;
        }
        try
        {
            if (!BCrypt.Net.BCrypt.Verify(password, hash))
            {
                logger.LogWarning("Login rejected for user {UserId}: password did not match.", id);
                return null;
            }
        }
        catch (BCrypt.Net.SaltParseException)
        {
            logger.LogError("Login rejected for user {UserId}: stored password hash is malformed.", id);
            return null;
        }
        var user = new AuthUser(id, reader.GetString(1), reader.GetString(2), reader.GetString(3), [], [], reader.GetBoolean(5));
        await reader.CloseAsync();
        user = user with { Roles = await ReadCodesAsync(connection, id, true, cancellationToken), Modules = await ReadCodesAsync(connection, id, false, cancellationToken) };
        await using var update = new SqlCommand("UPDATE auth.users SET last_login_at = SYSUTCDATETIME(), failed_login_attempts = 0 WHERE id = @id", connection);
        update.Parameters.AddWithValue("@id", id);
        await update.ExecuteNonQueryAsync(cancellationToken);
        return user;
    }

    public async Task<AuthUser?> ChangePasswordAsync(Guid userId, string currentPassword, string newPassword, CancellationToken cancellationToken)
    {
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var read = new SqlCommand("SELECT email, username, full_name, password_hash FROM auth.users WHERE id=@id AND is_active=1", connection);
        read.Parameters.AddWithValue("@id", userId);
        await using var reader = await read.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken) || !BCrypt.Net.BCrypt.Verify(currentPassword, reader.GetString(3))) return null;
        var email = reader.GetString(0); var username = reader.GetString(1); var fullName = reader.GetString(2);
        await reader.CloseAsync();
        await using var update = new SqlCommand("UPDATE auth.users SET password_hash=@hash,must_change_password=0,failed_login_attempts=0,locked_until=NULL,password_changed_at=SYSUTCDATETIME(),updated_at=SYSUTCDATETIME() WHERE id=@id", connection);
        update.Parameters.AddWithValue("@hash", BCrypt.Net.BCrypt.HashPassword(newPassword, 12)); update.Parameters.AddWithValue("@id", userId);
        await update.ExecuteNonQueryAsync(cancellationToken);
        return new AuthUser(userId, email, username, fullName, await ReadCodesAsync(connection,userId,true,cancellationToken), await ReadCodesAsync(connection,userId,false,cancellationToken), false);
    }

    public async Task<AuthUser?> CompleteTemporaryPasswordAsync(Guid userId, string newPassword, CancellationToken cancellationToken)
    {
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var read = new SqlCommand("SELECT email,username,full_name,password_hash FROM auth.users WHERE id=@id AND is_active=1 AND must_change_password=1", connection);
        read.Parameters.AddWithValue("@id", userId);
        await using var reader = await read.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken) || BCrypt.Net.BCrypt.Verify(newPassword, reader.GetString(3))) return null;
        var email=reader.GetString(0);var username=reader.GetString(1);var fullName=reader.GetString(2);
        await reader.CloseAsync();
        await using var update = new SqlCommand("UPDATE auth.users SET password_hash=@hash,must_change_password=0,failed_login_attempts=0,locked_until=NULL,password_changed_at=SYSUTCDATETIME(),updated_at=SYSUTCDATETIME() WHERE id=@id AND must_change_password=1",connection);
        update.Parameters.AddWithValue("@hash",BCrypt.Net.BCrypt.HashPassword(newPassword,12));update.Parameters.AddWithValue("@id",userId);
        if(await update.ExecuteNonQueryAsync(cancellationToken)!=1)return null;
        return new AuthUser(userId,email,username,fullName,await ReadCodesAsync(connection,userId,true,cancellationToken),await ReadCodesAsync(connection,userId,false,cancellationToken),false);
    }

    internal static async Task<string[]> ReadCodesAsync(SqlConnection connection, Guid id, bool roles, CancellationToken token)
    {
        var sql = roles
            ? "SELECT r.code FROM auth.user_roles ur JOIN auth.roles r ON r.id=ur.role_id WHERE ur.user_id=@id ORDER BY r.code"
            : "SELECT um.module_code FROM auth.user_modules um JOIN auth.modules m ON m.code=um.module_code WHERE um.user_id=@id ORDER BY m.sort_order";
        await using var command = new SqlCommand(sql, connection); command.Parameters.AddWithValue("@id", id);
        await using var reader = await command.ExecuteReaderAsync(token); var result = new List<string>();
        while (await reader.ReadAsync(token)) result.Add(reader.GetString(0));
        return [.. result];
    }
}
