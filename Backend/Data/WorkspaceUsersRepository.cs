using Backend.Contracts;
using Npgsql;
using NpgsqlTypes;

namespace Backend.Data;

public sealed class WorkspaceUsersRepository(NpgsqlDataSource dataSource)
{
    private const string UserColumns = """
        u.id,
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
        u.is_active,
        u.locked_until IS NOT NULL AND u.locked_until > now() AS is_locked,
        u.must_change_password,
        u.created_at,
        u.last_login_at
        """;

    public async Task<IReadOnlyList<WorkspaceUserResponse>> GetAllAsync(
        CancellationToken cancellationToken)
    {
        var sql = $"""
            SELECT {UserColumns}
            FROM auth.users AS u
            ORDER BY u.full_name, u.username;
            """;

        await using var command = dataSource.CreateCommand(sql);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        var users = new List<WorkspaceUserResponse>();
        while (await reader.ReadAsync(cancellationToken)) users.Add(ReadUser(reader));
        return users;
    }

    public async Task<WorkspaceUserResponse> CreateAsync(
        CreateWorkspaceUserRequest request,
        string temporaryPassword,
        Guid assignedBy,
        CancellationToken cancellationToken)
    {
        await using var connection = await dataSource.OpenConnectionAsync(cancellationToken);
        await using var transaction = await connection.BeginTransactionAsync(cancellationToken);

        const string createSql = """
            INSERT INTO auth.users (
                email, username, full_name, password_hash, is_active,
                must_change_password, password_changed_at, updated_at)
            VALUES (
                @email, @username, @full_name,
                crypt(@password, gen_salt('bf', 12)), @is_active,
                true, now(), now())
            RETURNING id;
            """;
        await using var create = new NpgsqlCommand(createSql, connection, transaction);
        create.Parameters.AddWithValue("email", NpgsqlDbType.Varchar, request.Email);
        create.Parameters.AddWithValue("username", NpgsqlDbType.Varchar, request.Username);
        create.Parameters.AddWithValue("full_name", NpgsqlDbType.Varchar, request.FullName);
        create.Parameters.AddWithValue("password", NpgsqlDbType.Text, temporaryPassword);
        create.Parameters.AddWithValue("is_active", request.IsActive);
        var userId = (Guid)(await create.ExecuteScalarAsync(cancellationToken)
            ?? throw new InvalidOperationException("PostgreSQL did not return the created user ID."));

        await ReplaceRoleAsync(connection, transaction, userId, request.Role, assignedBy, cancellationToken);
        await ReplaceModulesAsync(connection, transaction, userId, request.Modules, assignedBy, cancellationToken);
        await transaction.CommitAsync(cancellationToken);

        return await GetByIdAsync(userId, cancellationToken)
            ?? throw new InvalidOperationException("The created user could not be reloaded.");
    }

    public async Task<WorkspaceUserResponse?> UpdateAsync(
        Guid userId,
        UpdateWorkspaceUserRequest request,
        Guid assignedBy,
        CancellationToken cancellationToken)
    {
        await using var connection = await dataSource.OpenConnectionAsync(cancellationToken);
        await using var transaction = await connection.BeginTransactionAsync(cancellationToken);

        const string updateSql = """
            UPDATE auth.users
            SET is_active = @is_active,
                locked_until = CASE WHEN @is_active THEN NULL ELSE locked_until END,
                failed_login_attempts = CASE WHEN @is_active THEN 0 ELSE failed_login_attempts END,
                updated_at = now()
            WHERE id = @id;
            """;
        await using var update = new NpgsqlCommand(updateSql, connection, transaction);
        update.Parameters.AddWithValue("id", userId);
        update.Parameters.AddWithValue("is_active", request.IsActive);
        if (await update.ExecuteNonQueryAsync(cancellationToken) == 0)
        {
            await transaction.RollbackAsync(cancellationToken);
            return null;
        }

        await ReplaceRoleAsync(connection, transaction, userId, request.Role, assignedBy, cancellationToken);
        await ReplaceModulesAsync(connection, transaction, userId, request.Modules, assignedBy, cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return await GetByIdAsync(userId, cancellationToken);
    }

    public async Task<bool> ResetPasswordAsync(
        Guid userId,
        string temporaryPassword,
        CancellationToken cancellationToken)
    {
        const string sql = """
            UPDATE auth.users
            SET password_hash = crypt(@password, gen_salt('bf', 12)),
                must_change_password = true,
                failed_login_attempts = 0,
                locked_until = NULL,
                password_changed_at = now(),
                updated_at = now()
            WHERE id = @id;
            """;
        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("id", userId);
        command.Parameters.AddWithValue("password", NpgsqlDbType.Text, temporaryPassword);
        return await command.ExecuteNonQueryAsync(cancellationToken) == 1;
    }

    private async Task<WorkspaceUserResponse?> GetByIdAsync(
        Guid userId,
        CancellationToken cancellationToken)
    {
        var sql = $"""
            SELECT {UserColumns}
            FROM auth.users AS u
            WHERE u.id = @id;
            """;
        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("id", userId);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        return await reader.ReadAsync(cancellationToken) ? ReadUser(reader) : null;
    }

    private static async Task ReplaceRoleAsync(
        NpgsqlConnection connection,
        NpgsqlTransaction transaction,
        Guid userId,
        string role,
        Guid assignedBy,
        CancellationToken cancellationToken)
    {
        const string sql = """
            DELETE FROM auth.user_roles WHERE user_id = @user_id;
            INSERT INTO auth.user_roles (user_id, role_id, assigned_by)
            SELECT @user_id, id, @assigned_by
            FROM auth.roles
            WHERE code = @role;
            """;
        await using var command = new NpgsqlCommand(sql, connection, transaction);
        command.Parameters.AddWithValue("user_id", userId);
        command.Parameters.AddWithValue("role", NpgsqlDbType.Varchar, role);
        command.Parameters.AddWithValue("assigned_by", assignedBy);
        await command.ExecuteNonQueryAsync(cancellationToken);
    }

    private static async Task ReplaceModulesAsync(
        NpgsqlConnection connection,
        NpgsqlTransaction transaction,
        Guid userId,
        string[] modules,
        Guid assignedBy,
        CancellationToken cancellationToken)
    {
        const string sql = """
            DELETE FROM auth.user_modules WHERE user_id = @user_id;
            INSERT INTO auth.user_modules (user_id, module_code, assigned_by)
            SELECT @user_id, code, @assigned_by
            FROM auth.modules
            WHERE code = ANY(@modules);
            """;
        await using var command = new NpgsqlCommand(sql, connection, transaction);
        command.Parameters.AddWithValue("user_id", userId);
        command.Parameters.AddWithValue(
            "modules",
            NpgsqlDbType.Array | NpgsqlDbType.Varchar,
            modules);
        command.Parameters.AddWithValue("assigned_by", assignedBy);
        await command.ExecuteNonQueryAsync(cancellationToken);
    }

    private static WorkspaceUserResponse ReadUser(NpgsqlDataReader reader) => new(
        reader.GetGuid(0),
        reader.GetString(1),
        reader.GetString(2),
        reader.GetString(3),
        reader.GetFieldValue<string[]>(4),
        reader.GetFieldValue<string[]>(5),
        reader.GetBoolean(6),
        reader.GetBoolean(7),
        reader.GetBoolean(8),
        reader.GetFieldValue<DateTimeOffset>(9),
        reader.IsDBNull(10) ? null : reader.GetFieldValue<DateTimeOffset>(10));
}
