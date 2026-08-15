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
                   ARRAY(
                       SELECT r.code
                       FROM auth.user_roles AS ur
                       JOIN auth.roles AS r ON r.id = ur.role_id
                       WHERE ur.user_id = u.id
                       ORDER BY r.code
                   ) AS roles,
                   ARRAY(
                       SELECT um.module_code
                       FROM auth.user_modules AS um
                       JOIN auth.modules AS m ON m.code = um.module_code
                       WHERE um.user_id = u.id
                       ORDER BY m.sort_order
                   ) AS modules,
                   u.must_change_password
            FROM auth.users AS u
            WHERE (u.email = lower(trim(@identifier)) OR lower(u.username) = lower(trim(@identifier)))
              AND u.is_active = true
              AND (u.locked_until IS NULL OR u.locked_until <= now())
              AND u.password_hash = crypt(@password, u.password_hash);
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
            reader.GetFieldValue<string[]>(5),
            reader.GetBoolean(6));

        await reader.CloseAsync();
        await using var update = dataSource.CreateCommand("UPDATE auth.users SET last_login_at = now(), failed_login_attempts = 0 WHERE id = @id");
        update.Parameters.AddWithValue("id", user.Id);
        await update.ExecuteNonQueryAsync(cancellationToken);
        return user;
    }

    public async Task<AuthUser?> ChangePasswordAsync(
        Guid userId,
        string currentPassword,
        string newPassword,
        CancellationToken cancellationToken)
    {
        const string sql = """
            WITH updated AS (
                UPDATE auth.users
                SET password_hash = crypt(@new_password, gen_salt('bf', 12)),
                    must_change_password = false,
                    failed_login_attempts = 0,
                    locked_until = NULL,
                    password_changed_at = now(),
                    updated_at = now()
                WHERE id = @id
                  AND is_active = true
                  AND password_hash = crypt(@current_password, password_hash)
                RETURNING *
            )
            SELECT u.id,
                   u.email,
                   u.username,
                   u.full_name,
                   ARRAY(
                       SELECT r.code
                       FROM auth.user_roles AS ur
                       JOIN auth.roles AS r ON r.id = ur.role_id
                       WHERE ur.user_id = u.id
                       ORDER BY r.code
                   ) AS roles,
                   ARRAY(
                       SELECT um.module_code
                       FROM auth.user_modules AS um
                       JOIN auth.modules AS m ON m.code = um.module_code
                       WHERE um.user_id = u.id
                       ORDER BY m.sort_order
                   ) AS modules,
                   u.must_change_password
            FROM updated AS u;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("id", userId);
        command.Parameters.AddWithValue("current_password", currentPassword);
        command.Parameters.AddWithValue("new_password", newPassword);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken)) return null;
        return new AuthUser(
            reader.GetGuid(0),
            reader.GetString(1),
            reader.GetString(2),
            reader.GetString(3),
            reader.GetFieldValue<string[]>(4),
            reader.GetFieldValue<string[]>(5),
            reader.GetBoolean(6));
    }
}
