using System.Security.Cryptography;
using Microsoft.AspNetCore.WebUtilities;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed record RefreshSessionResult(string Token, DateTimeOffset ExpiresAt, AuthUser User);

public sealed class AuthSessionRepository(SqlConnectionFactory factory, AuthRepository users)
{
    private static readonly TimeSpan AbsoluteLifetime = TimeSpan.FromDays(7);
    private static readonly TimeSpan IdleLifetime = TimeSpan.FromHours(1);

    public async Task<RefreshSessionResult> CreateAsync(AuthUser user, CancellationToken token)
    {
        var now=DateTimeOffset.UtcNow; var id=Guid.NewGuid(); var secret=RandomNumberGenerator.GetBytes(64);
        await using var connection=factory.CreateConnection(); await connection.OpenAsync(token);
        await using var command=new SqlCommand("INSERT auth.refresh_sessions(id,user_id,token_hash,expires_at,idle_expires_at) VALUES(@id,@userId,@hash,@expires,@idle)",connection);
        command.Parameters.AddWithValue("@id",id); command.Parameters.AddWithValue("@userId",user.Id);
        command.Parameters.Add("@hash",System.Data.SqlDbType.Binary,32).Value=SHA256.HashData(secret);
        command.Parameters.AddWithValue("@expires",now+AbsoluteLifetime); command.Parameters.AddWithValue("@idle",now+IdleLifetime);
        await command.ExecuteNonQueryAsync(token);
        return new(Encode(id,secret),now+AbsoluteLifetime,user);
    }

    public async Task<RefreshSessionResult?> RotateAsync(string? rawToken, CancellationToken token)
    {
        if(!TryDecode(rawToken,out var id,out var secret)) return null;
        var hash=SHA256.HashData(secret); var now=DateTimeOffset.UtcNow; var replacementId=Guid.NewGuid(); var replacementSecret=RandomNumberGenerator.GetBytes(64);
        await using var connection=factory.CreateConnection(); await connection.OpenAsync(token);
        await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        Guid? userId=null; byte[]? storedHash=null;
        await using(var read=new SqlCommand("SELECT user_id,token_hash FROM auth.refresh_sessions WITH (UPDLOCK,HOLDLOCK) WHERE id=@id AND revoked_at IS NULL AND expires_at>@now AND idle_expires_at>@now",connection,transaction))
        {
            read.Parameters.AddWithValue("@id",id); read.Parameters.AddWithValue("@now",now);
            await using var reader=await read.ExecuteReaderAsync(token);
            if(await reader.ReadAsync(token)){userId=reader.GetGuid(0);storedHash=(byte[])reader[1];}
        }
        if(userId is null||storedHash is null){await transaction.RollbackAsync(token);return null;}
        if(!CryptographicOperations.FixedTimeEquals(hash,storedHash)){await transaction.RollbackAsync(token);return null;}
        await using(var revoke=new SqlCommand("UPDATE auth.refresh_sessions SET revoked_at=@now,replaced_by=@replacement WHERE id=@id",connection,transaction))
        { revoke.Parameters.AddWithValue("@now",now);revoke.Parameters.AddWithValue("@replacement",replacementId);revoke.Parameters.AddWithValue("@id",id);await revoke.ExecuteNonQueryAsync(token); }
        await using(var insert=new SqlCommand("INSERT auth.refresh_sessions(id,user_id,token_hash,expires_at,idle_expires_at) VALUES(@id,@userId,@hash,@expires,@idle)",connection,transaction))
        {
            insert.Parameters.AddWithValue("@id",replacementId);insert.Parameters.AddWithValue("@userId",userId.Value);
            insert.Parameters.Add("@hash",System.Data.SqlDbType.Binary,32).Value=SHA256.HashData(replacementSecret);
            insert.Parameters.AddWithValue("@expires",now+AbsoluteLifetime);insert.Parameters.AddWithValue("@idle",now+IdleLifetime);
            await insert.ExecuteNonQueryAsync(token);
        }
        await transaction.CommitAsync(token);
        var user=await users.GetActiveByIdAsync(userId.Value,token);
        if(user is null){await RevokeAllAsync(userId.Value,token);return null;}
        return new(Encode(replacementId,replacementSecret),now+AbsoluteLifetime,user);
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
