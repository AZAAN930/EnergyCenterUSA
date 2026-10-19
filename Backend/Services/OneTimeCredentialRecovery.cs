using System.Security.Cryptography;
using System.Text;
using Backend.Data;
using Microsoft.Data.SqlClient;

namespace Backend.Services;

public sealed class OneTimeCredentialRecovery(
    SqlConnectionFactory factory,
    IConfiguration configuration,
    ILogger<OneTimeCredentialRecovery> logger)
{
    public async Task ApplyAsync(CancellationToken cancellationToken)
    {
        if (!configuration.GetValue<bool>("AuthRecovery:Enabled")) return;

        var identifier = configuration["AuthRecovery:Identifier"]?.Trim();
        var password = configuration["AuthRecovery:Password"];
        var ticket = configuration["AuthRecovery:Ticket"]?.Trim();
        if (string.IsNullOrWhiteSpace(identifier)
            || string.IsNullOrWhiteSpace(password) || password.Length < 12
            || string.IsNullOrWhiteSpace(ticket) || ticket.Length < 16)
            throw new InvalidOperationException(
                "AuthRecovery requires an identifier, a password of at least 12 characters, and a unique ticket of at least 16 characters.");

        var ticketHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(ticket)));
        var passwordHash = BCrypt.Net.BCrypt.HashPassword(password, 12);
        const string sql = """
            SET XACT_ABORT ON;
            BEGIN TRANSACTION;

            IF EXISTS (SELECT 1 FROM auth.credential_recoveries WITH (UPDLOCK,HOLDLOCK) WHERE ticket_hash=@ticketHash)
            BEGIN
                COMMIT;
                SELECT 2;
                RETURN;
            END;

            DECLARE @userId uniqueidentifier=(
                SELECT TOP (1) id FROM auth.users WITH (UPDLOCK,HOLDLOCK)
                WHERE email=LOWER(LTRIM(RTRIM(@identifier)))
                   OR LOWER(username)=LOWER(LTRIM(RTRIM(@identifier)))
            );
            IF @userId IS NULL
            BEGIN
                ROLLBACK;
                SELECT 0;
                RETURN;
            END;

            UPDATE auth.users
            SET password_hash=@passwordHash,is_active=1,must_change_password=0,
                failed_login_attempts=0,locked_until=NULL,password_changed_at=SYSUTCDATETIME(),updated_at=SYSUTCDATETIME()
            WHERE id=@userId;
            UPDATE auth.refresh_sessions SET revoked_at=SYSUTCDATETIME()
            WHERE user_id=@userId AND revoked_at IS NULL;
            INSERT auth.credential_recoveries(ticket_hash,user_id) VALUES(@ticketHash,@userId);
            COMMIT;
            SELECT 1;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@identifier", identifier);
        command.Parameters.AddWithValue("@passwordHash", passwordHash);
        command.Parameters.AddWithValue("@ticketHash", ticketHash);
        var result = Convert.ToInt32(await command.ExecuteScalarAsync(cancellationToken));
        if (result == 0)
            throw new InvalidOperationException("AuthRecovery could not find the configured account.");
        logger.LogWarning(result == 1
            ? "One-time credential recovery was applied. Remove the AuthRecovery environment variables now."
            : "One-time credential recovery ticket was already applied; no credentials were changed.");
    }
}
