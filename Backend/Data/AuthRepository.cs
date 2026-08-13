using Npgsql;

namespace Backend.Data;

public sealed class AuthRepository(NpgsqlDataSource dataSource)
{
    public async Task<AuthUser?> VerifyCredentialsAsync(string identifier, string password, CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT u.id,
                   u.email,
                   u.username,
                   u.full_name,
                   COALESCE(array_agg(r.code ORDER BY r.code) FILTER (WHERE r.code IS NOT NULL), ARRAY[]::text[]) AS roles,
                   u.must_change_password
            FROM auth.users AS u
            LEFT JOIN auth.user_roles AS ur ON ur.user_id = u.id
            LEFT JOIN auth.roles AS r ON r.id = ur.role_id
            WHERE (u.email = lower(trim(@identifier)) OR lower(u.username) = lower(trim(@identifier)))
              AND u.is_active = true
              AND (u.locked_until IS NULL OR u.locked_until <= now())
              AND u.password_hash = crypt(@password, u.password_hash)
            GROUP BY u.id, u.email, u.username, u.full_name, u.must_change_password;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("identifier", identifier);
        command.Parameters.AddWithValue("password", password);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken)) return null;

        var user = new AuthUser(
            reader.GetGuid(0),
            reader.GetString(1),
            reader.GetString(2),
            reader.GetString(3),
            reader.GetFieldValue<string[]>(4),
            reader.GetBoolean(5));

        await reader.CloseAsync();
        await using var update = dataSource.CreateCommand("UPDATE auth.users SET last_login_at = now(), failed_login_attempts = 0 WHERE id = @id");
        update.Parameters.AddWithValue("id", user.Id);
        await update.ExecuteNonQueryAsync(cancellationToken);
        return user;
    }
}
