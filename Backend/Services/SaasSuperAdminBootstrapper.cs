using Backend.Data;
using Microsoft.Data.SqlClient;

namespace Backend.Services;

public sealed class SaasSuperAdminBootstrapper(
    SqlConnectionFactory factory, IConfiguration configuration,
    ILogger<SaasSuperAdminBootstrapper> logger)
{
  public async Task ApplyAsync(CancellationToken token)
  {
    if (!configuration.GetValue<bool>("SaasSuperAdmin:Enabled")) return;
    var username = configuration["SaasSuperAdmin:Username"]?.Trim();
    var email = configuration["SaasSuperAdmin:Email"]?.Trim().ToLowerInvariant();
    var name = configuration["SaasSuperAdmin:FullName"]?.Trim() ?? "SaaS Super Admin";
    var password = configuration["SaasSuperAdmin:Password"];
    if (string.IsNullOrWhiteSpace(username) || string.IsNullOrWhiteSpace(email) ||
        string.IsNullOrWhiteSpace(password) || password.Length < 12)
      throw new InvalidOperationException("Enabled SaasSuperAdmin bootstrap requires username, email, and a password of at least 12 characters.");

    const string sql = """
      SET XACT_ABORT ON; BEGIN TRANSACTION;
      DECLARE @userId uniqueidentifier=(SELECT TOP(1) id FROM auth.users WHERE username=@username OR email=@email);
      IF @userId IS NULL BEGIN
        SET @userId=NEWID();
        INSERT auth.users(id,email,username,full_name,password_hash,is_active,must_change_password,
          failed_login_attempts,password_changed_at,created_at,updated_at)
        VALUES(@userId,@email,@username,@name,@hash,1,0,0,SYSUTCDATETIME(),SYSUTCDATETIME(),SYSUTCDATETIME());
      END ELSE BEGIN
        UPDATE auth.users SET email=@email,username=@username,full_name=@name,
          password_hash=CASE WHEN @rotate=1 THEN @hash ELSE password_hash END,
          is_active=1,must_change_password=0,failed_login_attempts=0,locked_until=NULL,
          password_changed_at=CASE WHEN @rotate=1 THEN SYSUTCDATETIME() ELSE password_changed_at END,
          updated_at=SYSUTCDATETIME() WHERE id=@userId;
      END;
      DECLARE @roleId smallint=(SELECT id FROM auth.roles WHERE code='super_admin');
      IF @roleId IS NULL THROW 51030, 'The super_admin role is missing.', 1;
      IF NOT EXISTS(SELECT 1 FROM auth.user_roles WHERE user_id=@userId AND role_id=@roleId)
        INSERT auth.user_roles(user_id,role_id,assigned_by) VALUES(@userId,@roleId,@userId);
      COMMIT;
      """;
    await using var connection = factory.CreateConnection(); await connection.OpenAsync(token);
    await using var command = new SqlCommand(sql, connection);
    command.Parameters.AddWithValue("@username", username);
    command.Parameters.AddWithValue("@email", email);
    command.Parameters.AddWithValue("@name", name);
    command.Parameters.AddWithValue("@hash", BCrypt.Net.BCrypt.HashPassword(password, 12));
    command.Parameters.AddWithValue("@rotate", configuration.GetValue<bool>("SaasSuperAdmin:RotatePassword"));
    await command.ExecuteNonQueryAsync(token);
    logger.LogInformation("SaaS Super Admin bootstrap applied for {Username}.", username);
  }
}
