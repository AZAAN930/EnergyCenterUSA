using Backend.Contracts;
using Microsoft.Data.SqlClient;
using System.Data;

namespace Backend.Data;

public sealed class ProspectsRepository(SqlConnectionFactory factory, ILogger<ProspectsRepository> logger)
{
    private const string IdempotencyIndexName = "UX_prospects_idempotency_key";
    private const string Columns = "id,display_id,name,type,phone,email,address,zipcode,status,created_at,updated_at,email_subject,email_body";

    public async Task<(ProspectResponse Prospect, bool Created)> CreateAsync(
        CreateProspectRequest request,
        string actor,
        string? idempotencyKey,
        CancellationToken token)
    {
        if (idempotencyKey is not null)
        {
            var existing = await GetByIdempotencyKeyAsync(idempotencyKey, token);
            if (existing is not null) return (existing, false);
        }

        const string sql = """
            EXEC sys.sp_set_session_context @key=N'app.actor', @value=@actor;
            INSERT INTO lead_management.prospects(name,type,phone,email,address,zipcode,status,idempotency_key)
            VALUES(@name,@type,NULLIF(LTRIM(RTRIM(@phone)),''),NULLIF(LTRIM(RTRIM(@email)),''),NULLIF(LTRIM(RTRIM(@address)),''),NULLIF(LTRIM(RTRIM(@zipcode)),''),@status,@idempotencyKey);
            SELECT id,display_id,name,type,phone,email,address,zipcode,status,created_at,updated_at,email_subject,email_body FROM lead_management.prospects WHERE id=CONVERT(bigint,SCOPE_IDENTITY());
            """;
        try
        {
            await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c);
            Add(cmd,"@actor",actor); Add(cmd,"@name",request.Name.Trim()); Add(cmd,"@type",request.Type.Trim()); Add(cmd,"@phone",request.Phone); Add(cmd,"@email",request.Email); Add(cmd,"@address",request.Address); Add(cmd,"@zipcode",request.Zipcode); Add(cmd,"@status",request.Status?.Trim() ?? "Queued");
            cmd.Parameters.Add("@idempotencyKey", SqlDbType.VarChar, 128).Value = (object?)idempotencyKey ?? DBNull.Value;
            await using var r=await cmd.ExecuteReaderAsync(token); if(!await r.ReadAsync(token)) throw new InvalidOperationException("SQL Server did not return the created prospect."); return (Read(r), true);
        }
        catch (SqlException ex) when (idempotencyKey is not null && IsIdempotencyKeyConflict(ex))
        {
            var existing = await GetByIdempotencyKeyAsync(idempotencyKey, token);
            return existing is null
                ? throw new InvalidOperationException("The idempotent prospect insert conflicted, but the existing prospect could not be read.", ex)
                : (existing, false);
        }
    }

    public async Task<ProspectResponse?> GetByIdempotencyKeyAsync(string idempotencyKey, CancellationToken token)
    {
        await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand($"SELECT {Columns} FROM lead_management.prospects WHERE idempotency_key=@idempotencyKey",c);
        cmd.Parameters.Add("@idempotencyKey", SqlDbType.VarChar, 128).Value=idempotencyKey;
        await using var r=await cmd.ExecuteReaderAsync(token); return await r.ReadAsync(token)?Read(r):null;
    }

    public async Task<ProspectResponse?> UpdateStatusAsync(long id,string status,string actor,CancellationToken token)
    {
        var sql=$"""EXEC sys.sp_set_session_context @key=N'app.actor', @value=@actor; UPDATE lead_management.prospects SET status=@status,updated_at=SYSUTCDATETIME() WHERE id=@id; SELECT {Columns} FROM lead_management.prospects WHERE id=@id;""";
        await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c); Add(cmd,"@id",id); Add(cmd,"@status",status.Trim()); Add(cmd,"@actor",actor);
        await using var r=await cmd.ExecuteReaderAsync(token); return await r.ReadAsync(token)?Read(r):null;
    }

    public async Task<ProspectEmailContentResponse?> UpdateEmailContentAsync(long id,string subject,string body,CancellationToken token)
    {
        const string sql="UPDATE lead_management.prospects SET email_subject=@subject,email_body=@body,updated_at=SYSUTCDATETIME() WHERE id=@id; SELECT id,display_id,email_subject,email_body,updated_at FROM lead_management.prospects WHERE id=@id";
        await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c); Add(cmd,"@id",id); Add(cmd,"@subject",subject); Add(cmd,"@body",body); await using var r=await cmd.ExecuteReaderAsync(token);
        return await r.ReadAsync(token)?new(r.GetInt64(0),r.GetString(1),r.GetString(2),r.GetString(3),r.GetFieldValue<DateTimeOffset>(4)):null;
    }

    public async Task<ProspectResponse?> GetByIdAsync(long id,CancellationToken token)
    { await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand($"SELECT {Columns} FROM lead_management.prospects WHERE id=@id",c); Add(cmd,"@id",id); await using var r=await cmd.ExecuteReaderAsync(token); return await r.ReadAsync(token)?Read(r):null; }

    public async Task<(IReadOnlyList<ProspectResponse> Items,long TotalCount)> GetPageAsync(int page,int pageSize,string? status,string? type,string searchField,string? search,DateOnly? createdFrom,DateOnly? createdTo,DateOnly? updatedFrom,DateOnly? updatedTo,CancellationToken token)
    {
        const string sql="""
            SELECT id,display_id,name,type,phone,email,address,zipcode,status,created_at,updated_at,email_subject,email_body,COUNT_BIG(*) OVER()
            FROM lead_management.prospects
            WHERE email_opted_out=0 AND (@status IS NULL OR status=@status) AND (@type IS NULL OR type=@type)
              AND (@search IS NULL OR (@field='id' AND (display_id LIKE @search OR CONVERT(varchar(30),id) LIKE @search)) OR (@field='name' AND name LIKE @search) OR (@field='zipcode' AND zipcode LIKE @search))
              AND (@cf IS NULL OR created_at>=@cf) AND (@ct IS NULL OR created_at<DATEADD(day,1,@ct)) AND (@uf IS NULL OR updated_at>=@uf) AND (@ut IS NULL OR updated_at<DATEADD(day,1,@ut))
            ORDER BY created_at DESC,id DESC OFFSET ((@page-1)*@size) ROWS FETCH NEXT @size ROWS ONLY;
            """;
        try { return await Page(sql); } catch(SqlException ex) when(ex.IsTransient && !token.IsCancellationRequested) { logger.LogWarning(ex,"SQL Server connection interrupted; retrying once."); await Task.Delay(150,token); return await Page(sql); }
        async Task<(IReadOnlyList<ProspectResponse>,long)> Page(string query){ await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(query,c); Add(cmd,"@page",page);Add(cmd,"@size",pageSize);Add(cmd,"@status",status);Add(cmd,"@type",type);Add(cmd,"@field",searchField);Add(cmd,"@search",string.IsNullOrWhiteSpace(search)?null:$"%{search}%");Add(cmd,"@cf",createdFrom?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@ct",createdTo?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@uf",updatedFrom?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@ut",updatedTo?.ToDateTime(TimeOnly.MinValue)); var items=new List<ProspectResponse>();long total=0;await using var r=await cmd.ExecuteReaderAsync(token);while(await r.ReadAsync(token)){total=r.GetInt64(13);items.Add(Read(r));}return(items,total);}
    }

    private static void Add(SqlCommand c,string n,object? v)=>c.Parameters.AddWithValue(n,v??DBNull.Value);
    private static bool IsIdempotencyKeyConflict(SqlException exception) =>
        exception.Errors.Cast<SqlError>().Any(error =>
            error.Number is 2601 or 2627
            && error.Message.Contains(IdempotencyIndexName, StringComparison.OrdinalIgnoreCase));
    private static ProspectResponse Read(SqlDataReader r)=>new(r.GetInt64(0),r.GetString(1),r.GetString(2),r.GetString(3),r.IsDBNull(4)?null:r.GetString(4),r.IsDBNull(5)?null:r.GetString(5),r.IsDBNull(6)?null:r.GetString(6),r.IsDBNull(7)?null:r.GetString(7),r.GetString(8),r.GetFieldValue<DateTimeOffset>(9),r.GetFieldValue<DateTimeOffset>(10),r.IsDBNull(11)?null:r.GetString(11),r.IsDBNull(12)?null:r.GetString(12));
}
