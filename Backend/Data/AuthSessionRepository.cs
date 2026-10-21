using System.Security.Cryptography;
using Microsoft.AspNetCore.WebUtilities;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed record RefreshSessionResult(Guid SessionId, string Token, DateTimeOffset ExpiresAt, bool RememberMe, AuthUser User);

public interface IAuthSessionValidator
{
    Task<bool> IsActiveAsync(Guid sessionId,Guid userId,CancellationToken token);
}

public sealed class AuthSessionRepository(SqlConnectionFactory factory, AuthRepository users):IAuthSessionValidator
{
    private static readonly TimeSpan AbsoluteLifetime = TimeSpan.FromDays(7);
    private static readonly TimeSpan IdleLifetime = TimeSpan.FromHours(1);

    public async Task<RefreshSessionResult> CreateAsync(AuthUser user, CancellationToken token, bool worker = false, bool rememberMe = false)
    {
        var now=DateTimeOffset.UtcNow; var id=Guid.NewGuid(); var secret=RandomNumberGenerator.GetBytes(64);var sessionType=worker?"worker":"interactive";
        await using var connection=factory.CreateConnection(); await connection.OpenAsync(token);
        await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        // Serialize logins for this user so simultaneous requests leave only
        // the newest session of the same type active. Worker authentication must
        // never displace the user's interactive browser session.
        await using(var userLock=new SqlCommand(
            "SELECT id FROM auth.users WITH (UPDLOCK,HOLDLOCK) WHERE id=@userId",
            connection,transaction))
        {
            userLock.Parameters.AddWithValue("@userId",user.Id);
            if(await userLock.ExecuteScalarAsync(token) is null)
            {
                await transaction.RollbackAsync(token);
                throw new InvalidOperationException("The user no longer exists.");
            }
        }
        await using(var revoke=new SqlCommand(
            "UPDATE auth.refresh_sessions SET revoked_at=COALESCE(revoked_at,@now) WHERE user_id=@userId AND session_type=@sessionType",
            connection,transaction))
        {
            revoke.Parameters.AddWithValue("@now",now);
            revoke.Parameters.AddWithValue("@userId",user.Id);
            revoke.Parameters.AddWithValue("@sessionType",sessionType);
            await revoke.ExecuteNonQueryAsync(token);
        }
        await using(var command=new SqlCommand(
            "INSERT auth.refresh_sessions(id,user_id,token_hash,expires_at,idle_expires_at,session_type,remember_me) VALUES(@id,@userId,@hash,@expires,@idle,@sessionType,@rememberMe)",
            connection,transaction))
        {
            command.Parameters.AddWithValue("@id",id); command.Parameters.AddWithValue("@userId",user.Id);
            command.Parameters.Add("@hash",System.Data.SqlDbType.Binary,32).Value=SHA256.HashData(secret);
            command.Parameters.AddWithValue("@expires",now+AbsoluteLifetime); command.Parameters.AddWithValue("@idle",now+IdleLifetime);
            command.Parameters.AddWithValue("@sessionType",sessionType);
            command.Parameters.AddWithValue("@rememberMe",rememberMe);
            await command.ExecuteNonQueryAsync(token);
        }
        await transaction.CommitAsync(token);
        return new(id,Encode(id,secret),now+AbsoluteLifetime,rememberMe,user);
    }

    public async Task<RefreshSessionResult?> RotateAsync(string? rawToken, CancellationToken token)
    {
        if(!TryDecode(rawToken,out var id,out var secret)) return null;
        var hash=SHA256.HashData(secret);var now=DateTimeOffset.UtcNow;var refreshedIdle=now+IdleLifetime;
        await using var connection=factory.CreateConnection(); await connection.OpenAsync(token);
        Guid? userId=null;
        await using(var lookup=new SqlCommand("SELECT user_id FROM auth.refresh_sessions WHERE id=@id",connection))
        {
            lookup.Parameters.AddWithValue("@id",id);
            var value=await lookup.ExecuteScalarAsync(token);
            if(value is Guid foundUserId)userId=foundUserId;
        }
        if(userId is null)return null;
        await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        await using(var userLock=new SqlCommand(
            "SELECT id FROM auth.users WITH (UPDLOCK,HOLDLOCK) WHERE id=@userId",
            connection,transaction))
        {
            userLock.Parameters.AddWithValue("@userId",userId.Value);
            if(await userLock.ExecuteScalarAsync(token) is null)
            {
                await transaction.RollbackAsync(token);
                return null;
            }
        }
        byte[]? storedHash=null;DateTimeOffset? expiresAt=null;string? sessionType=null;var rememberMe=false;
        await using(var read=new SqlCommand("SELECT token_hash,expires_at,session_type,remember_me FROM auth.refresh_sessions WITH (UPDLOCK,HOLDLOCK) WHERE id=@id AND user_id=@userId AND revoked_at IS NULL AND expires_at>@now AND idle_expires_at>@now",connection,transaction))
        {
            read.Parameters.AddWithValue("@id",id);read.Parameters.AddWithValue("@userId",userId.Value);read.Parameters.AddWithValue("@now",now);
            await using var reader=await read.ExecuteReaderAsync(token);
            if(await reader.ReadAsync(token))
            {
                storedHash=(byte[])reader[0];
                expiresAt=reader.GetFieldValue<DateTimeOffset>(1);
                sessionType=reader.GetString(2);
                rememberMe=reader.GetBoolean(3);
            }
        }
        if(storedHash is null||expiresAt is null||sessionType is null){await transaction.RollbackAsync(token);return null;}
        if(!CryptographicOperations.FixedTimeEquals(hash,storedHash)){await transaction.RollbackAsync(token);return null;}
        // Tabs and the Control Hub share this secure cookie. Keep the logical
        // session ID stable during refresh so they do not invalidate each other.
        // Any other session of the same type for this user is still displaced.
        await using(var revokeOthers=new SqlCommand("UPDATE auth.refresh_sessions SET revoked_at=COALESCE(revoked_at,@now) WHERE user_id=@userId AND id<>@id AND session_type=@sessionType",connection,transaction))
        {
            revokeOthers.Parameters.AddWithValue("@now",now);revokeOthers.Parameters.AddWithValue("@userId",userId.Value);revokeOthers.Parameters.AddWithValue("@id",id);
            revokeOthers.Parameters.AddWithValue("@sessionType",sessionType);
            await revokeOthers.ExecuteNonQueryAsync(token);
        }
        await using(var extend=new SqlCommand("UPDATE auth.refresh_sessions SET idle_expires_at=CASE WHEN expires_at<@idle THEN expires_at ELSE @idle END WHERE id=@id",connection,transaction))
        {
            extend.Parameters.AddWithValue("@idle",refreshedIdle);extend.Parameters.AddWithValue("@id",id);
            await extend.ExecuteNonQueryAsync(token);
        }
        await transaction.CommitAsync(token);
        var user=await users.GetActiveByIdAsync(userId.Value,token);
        if(user is null){await RevokeAllAsync(userId.Value,token);return null;}
        return new(id,rawToken!,expiresAt.Value,rememberMe,user);
    }

    public async Task<bool> IsActiveAsync(Guid sessionId,Guid userId,CancellationToken token)
    {
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var command=new SqlCommand("SELECT COUNT_BIG(1) FROM auth.refresh_sessions session JOIN auth.users users ON users.id=session.user_id WHERE session.id=@sessionId AND session.user_id=@userId AND session.revoked_at IS NULL AND session.expires_at>SYSUTCDATETIME() AND session.idle_expires_at>SYSUTCDATETIME() AND users.is_active=1",connection);
        command.Parameters.AddWithValue("@sessionId",sessionId);command.Parameters.AddWithValue("@userId",userId);
        return Convert.ToInt64(await command.ExecuteScalarAsync(token))==1;
    }

    public async Task RevokeAsync(string? rawToken,CancellationToken token)
    {
        if(!TryDecode(rawToken,out var id,out _)) return;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var command=new SqlCommand("UPDATE auth.refresh_sessions SET revoked_at=COALESCE(revoked_at,SYSUTCDATETIME()) WHERE id=@id",connection);
        command.Parameters.AddWithValue("@id",id);await command.ExecuteNonQueryAsync(token);
    }

    public async Task RevokeAllAsync(Guid userId,CancellationToken token)
    {
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var command=new SqlCommand("UPDATE auth.refresh_sessions SET revoked_at=COALESCE(revoked_at,SYSUTCDATETIME()) WHERE user_id=@userId",connection);
        command.Parameters.AddWithValue("@userId",userId);await command.ExecuteNonQueryAsync(token);
    }

    private static string Encode(Guid id,byte[] secret)=>$"{id:N}.{WebEncoders.Base64UrlEncode(secret)}";
    private static bool TryDecode(string? value,out Guid id,out byte[] secret)
    {
        id=default;secret=[];var parts=value?.Split('.',2);
        if(parts is not {Length:2}||!Guid.TryParseExact(parts[0],"N",out id))return false;
        try{secret=WebEncoders.Base64UrlDecode(parts[1]);return secret.Length==64;}catch(FormatException){return false;}
    }
}
