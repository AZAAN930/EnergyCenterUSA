using Backend.Contracts;
using Microsoft.Data.SqlClient;
using System.Data;
using System.Text.Json;
using Backend.Security;

namespace Backend.Data;

public sealed class ProspectsRepository(SqlConnectionFactory factory, ILogger<ProspectsRepository> logger, ITenantContextAccessor tenantAccessor)
{
    private const string IdempotencyIndexName = "UX_prospects_idempotency_key";
    private const string NormalizedEmailIndexName = "UX_prospects_normalized_email";
    private const string Columns = "id,display_id,name,type,phone,email,address,website,zipcode,status,created_at,updated_at,email_subject,email_body,source_job_id";

    public async Task<(ProspectResponse Prospect, bool Created)> CreateAsync(
        CreateProspectRequest request,
        string actor,
        string? idempotencyKey,
        CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        if (idempotencyKey is not null)
        {
            var existing = await GetByIdempotencyKeyAsync(idempotencyKey, token);
            if (existing is not null) return (existing, false);
        }

        var normalizedEmail = ProspectEmailNormalizer.Normalize(request.Email);

        const string sql = """
            EXEC sys.sp_set_session_context @key=N'app.actor', @value=@actor;
            IF @normalizedEmail IS NOT NULL AND EXISTS (
                SELECT 1
                FROM lead_management.unsubscribe_emails WITH (UPDLOCK, HOLDLOCK, INDEX(UX_unsubscribe_active_email))
                WHERE company_id=@companyId AND email=@normalizedEmail AND resubscribed_at IS NULL
            )
                THROW 51009, 'EMAIL_SUPPRESSED', 1;
            INSERT INTO lead_management.prospects(company_id,owner_user_id,name,type,phone,email,normalized_email,address,website,zipcode,status,idempotency_key,source_job_id)
            VALUES(@companyId,@ownerUserId,@name,@type,NULLIF(LTRIM(RTRIM(@phone)),''),@email,@normalizedEmail,NULLIF(LTRIM(RTRIM(@address)),''),NULLIF(LTRIM(RTRIM(@website)),''),NULLIF(LTRIM(RTRIM(@zipcode)),''),@status,@idempotencyKey,@sourceJobId);
            SELECT id,display_id,name,type,phone,email,address,website,zipcode,status,created_at,updated_at,email_subject,email_body,source_job_id FROM lead_management.prospects WHERE company_id=@companyId AND id=CONVERT(bigint,SCOPE_IDENTITY());
            """;
        try
        {
            await using var c=factory.CreateConnection(); await c.OpenAsync(token);
            await using var transaction = (SqlTransaction)await c.BeginTransactionAsync(IsolationLevel.Serializable, token);
            await using var cmd=new SqlCommand(sql,c,transaction);
            AddTenant(cmd, tenant); Add(cmd,"@actor",actor); Add(cmd,"@name",request.Name.Trim()); Add(cmd,"@type",request.Type.Trim()); Add(cmd,"@phone",request.Phone); Add(cmd,"@email",normalizedEmail); Add(cmd,"@address",request.Address); Add(cmd,"@website",request.Website); Add(cmd,"@zipcode",request.Zipcode); Add(cmd,"@status",request.Status?.Trim() ?? "Queued");
            cmd.Parameters.Add("@normalizedEmail", SqlDbType.VarChar, 320).Value = (object?)normalizedEmail ?? DBNull.Value;
            cmd.Parameters.Add("@idempotencyKey", SqlDbType.VarChar, 128).Value = (object?)idempotencyKey ?? DBNull.Value;
            cmd.Parameters.Add("@sourceJobId", SqlDbType.UniqueIdentifier).Value = (object?)request.SourceJobId ?? DBNull.Value;
            await using var r=await cmd.ExecuteReaderAsync(token); if(!await r.ReadAsync(token)) throw new InvalidOperationException("SQL Server did not return the created prospect.");
            var prospect = Read(r);
            await r.DisposeAsync();
            await transaction.CommitAsync(token);
            return (prospect, true);
        }
        catch (SqlException ex) when (ex.Number == 51009)
        {
            throw new ProspectEmailSuppressedException(normalizedEmail!, ex);
        }
        catch (SqlException ex) when (IsIdempotencyKeyConflict(ex) || IsNormalizedEmailConflict(ex))
        {
            if (idempotencyKey is not null)
            {
                var existing = await GetByIdempotencyKeyAsync(idempotencyKey, token);
                if (existing is not null) return (existing, false);
                if (IsIdempotencyKeyConflict(ex))
                    throw new InvalidOperationException("The idempotent prospect insert conflicted, but the existing prospect could not be read.", ex);
            }

            if (normalizedEmail is not null && IsNormalizedEmailConflict(ex))
                throw new ProspectEmailAlreadyExistsException(normalizedEmail, ex);

            throw;
        }
    }

    public async Task<ProspectResponse?> GetByIdempotencyKeyAsync(string idempotencyKey, CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent(); await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand($"SELECT {Columns} FROM lead_management.prospects WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND idempotency_key=@idempotencyKey",c); AddTenant(cmd,tenant);
        cmd.Parameters.Add("@idempotencyKey", SqlDbType.VarChar, 128).Value=idempotencyKey;
        await using var r=await cmd.ExecuteReaderAsync(token); return await r.ReadAsync(token)?Read(r):null;
    }

    public async Task<IReadOnlySet<string>> GetExistingNormalizedEmailsAsync(
        IReadOnlyCollection<string> normalizedEmails,
        CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();
        const string sql = """
            SELECT DISTINCT p.normalized_email
            FROM OPENJSON(@emails) WITH (normalized_email varchar(320) '$') requested
            INNER JOIN lead_management.prospects p
                ON p.normalized_email = requested.normalized_email
               AND p.company_id=@companyId AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId);
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        AddTenant(command, tenant);
        command.Parameters.Add("@emails", SqlDbType.NVarChar, -1).Value =
            JsonSerializer.Serialize(normalizedEmails);
        await using var reader = await command.ExecuteReaderAsync(token);
        var existingEmails = new HashSet<string>(StringComparer.Ordinal);
        while (await reader.ReadAsync(token)) existingEmails.Add(reader.GetString(0));
        return existingEmails;
    }

    public async Task<NormalizedEmailMatches> GetNormalizedEmailMatchesAsync(
        IReadOnlyCollection<string> normalizedEmails,
        CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();
        const string sql = """
            SELECT requested.normalized_email,
                   CONVERT(bit, CASE WHEN p.normalized_email IS NULL THEN 0 ELSE 1 END),
                   CONVERT(bit, CASE WHEN u.email IS NULL THEN 0 ELSE 1 END)
            FROM (SELECT DISTINCT normalized_email
                  FROM OPENJSON(@emails) WITH (normalized_email varchar(320) '$')) requested
            LEFT JOIN lead_management.prospects p
                ON p.normalized_email=requested.normalized_email AND p.company_id=@companyId AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId)
            LEFT JOIN lead_management.unsubscribe_emails u
                ON u.email=requested.normalized_email AND u.company_id=@companyId AND u.resubscribed_at IS NULL;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        AddTenant(command, tenant);
        command.Parameters.Add("@emails", SqlDbType.NVarChar, -1).Value = JsonSerializer.Serialize(normalizedEmails);
        await using var reader = await command.ExecuteReaderAsync(token);
        var prospects = new HashSet<string>(StringComparer.Ordinal);
        var suppressed = new HashSet<string>(StringComparer.Ordinal);
        while (await reader.ReadAsync(token))
        {
            var email = reader.GetString(0);
            if (reader.GetBoolean(1)) prospects.Add(email);
            if (reader.GetBoolean(2)) suppressed.Add(email);
        }
        return new NormalizedEmailMatches(prospects, suppressed);
    }

    public async Task<ProspectResponse?> UpdateStatusAsync(long id,string status,string actor,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent(); var sql=$"""EXEC sys.sp_set_session_context @key=N'app.actor', @value=@actor; UPDATE lead_management.prospects SET status=@status,updated_at=SYSUTCDATETIME() WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id AND (status=@status OR (status='Queued' AND @status='Email Sent') OR (status='Email Sent' AND @status='Email Opened')); SELECT {Columns} FROM lead_management.prospects WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id;""";
        await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c); AddTenant(cmd,tenant); Add(cmd,"@id",id); Add(cmd,"@status",status.Trim()); Add(cmd,"@actor",actor);
        await using var r=await cmd.ExecuteReaderAsync(token); return await r.ReadAsync(token)?Read(r):null;
    }

    public async Task<ProspectEmailContentResponse?> UpdateEmailContentAsync(long id,string subject,string body,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent(); const string sql="UPDATE lead_management.prospects SET email_subject=@subject,email_body=@body,updated_at=SYSUTCDATETIME() WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id; SELECT id,display_id,email_subject,email_body,updated_at FROM lead_management.prospects WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id";
        await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c); AddTenant(cmd,tenant); Add(cmd,"@id",id); Add(cmd,"@subject",subject); Add(cmd,"@body",body); await using var r=await cmd.ExecuteReaderAsync(token);
        return await r.ReadAsync(token)?new(r.GetInt64(0),r.GetString(1),r.GetString(2),r.GetString(3),r.GetFieldValue<DateTimeOffset>(4)):null;
    }

    public async Task<ProspectResponse?> GetByIdAsync(long id,CancellationToken token)
    { var tenant=tenantAccessor.RequireCurrent(); return await GetByIdAsync(tenant.CompanyId,tenant.OwnerUserIdFilter,id,token); }

    internal async Task<ProspectResponse?> GetByIdAsync(Guid companyId,Guid? ownerUserId,long id,CancellationToken token)
    { await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand($"SELECT {Columns} FROM lead_management.prospects WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id",c); Add(cmd,"@companyId",companyId);Add(cmd,"@ownerUserId",ownerUserId);Add(cmd,"@id",id); await using var r=await cmd.ExecuteReaderAsync(token); return await r.ReadAsync(token)?Read(r):null; }

    public async Task<(IReadOnlyList<ProspectResponse> Items,long TotalCount)> GetPageAsync(int page,int pageSize,string? status,string? type,string searchField,string? search,DateOnly? createdFrom,DateOnly? createdTo,DateOnly? updatedFrom,DateOnly? updatedTo,Guid? ownerUserId,CancellationToken token)
    {
        const string sql="""
            SELECT id,display_id,name,type,phone,email,address,website,zipcode,status,created_at,updated_at,email_subject,email_body,source_job_id,COUNT_BIG(*) OVER()
            FROM lead_management.prospects
            WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND email_opted_out=0 AND (@status IS NULL OR status=@status) AND (@type IS NULL OR type=@type)
              AND (@search IS NULL OR (@field='all' AND (name LIKE @search OR normalized_email LIKE @search OR phone LIKE @search OR type LIKE @search OR address LIKE @search OR zipcode LIKE @search)) OR (@field='id' AND (display_id LIKE @search OR CONVERT(varchar(30),id) LIKE @search)) OR (@field='name' AND name LIKE @search) OR (@field='zipcode' AND zipcode LIKE @search) OR (@field='email' AND normalized_email=@search))
              AND (@cf IS NULL OR created_at>=@cf) AND (@ct IS NULL OR created_at<DATEADD(day,1,@ct)) AND (@uf IS NULL OR updated_at>=@uf) AND (@ut IS NULL OR updated_at<DATEADD(day,1,@ut))
            ORDER BY created_at DESC,id DESC OFFSET ((@page-1)*@size) ROWS FETCH NEXT @size ROWS ONLY;
            """;
        var tenant=tenantAccessor.RequireCurrent(); try { return await Page(sql); } catch(SqlException ex) when(ex.IsTransient && !token.IsCancellationRequested) { logger.LogWarning(ex,"SQL Server connection interrupted; retrying once."); await Task.Delay(150,token); return await Page(sql); }
        async Task<(IReadOnlyList<ProspectResponse>,long)> Page(string query){ await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(query,c); Add(cmd,"@companyId",tenant.CompanyId);Add(cmd,"@ownerUserId",tenant.ResolveOwnerUserId(ownerUserId));Add(cmd,"@page",page);Add(cmd,"@size",pageSize);Add(cmd,"@status",status);Add(cmd,"@type",type);Add(cmd,"@field",searchField);Add(cmd,"@search",string.IsNullOrWhiteSpace(search)?null:searchField=="email"?search:$"%{search}%");Add(cmd,"@cf",createdFrom?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@ct",createdTo?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@uf",updatedFrom?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@ut",updatedTo?.ToDateTime(TimeOnly.MinValue)); var items=new List<ProspectResponse>();long total=0;await using var r=await cmd.ExecuteReaderAsync(token);while(await r.ReadAsync(token)){total=r.GetInt64(15);items.Add(Read(r));}return(items,total);}
    }

    private static void Add(SqlCommand c,string n,object? v)=>c.Parameters.AddWithValue(n,v??DBNull.Value);
    private static void AddTenant(SqlCommand command,TenantContext tenant){Add(command,"@companyId",tenant.CompanyId);Add(command,"@ownerUserId",tenant.OwnerUserIdFilter);}
    private static bool IsIdempotencyKeyConflict(SqlException exception) =>
        exception.Errors.Cast<SqlError>().Any(error => IsIndexConflict(error.Number, error.Message, IdempotencyIndexName));
    private static bool IsNormalizedEmailConflict(SqlException exception) =>
        exception.Errors.Cast<SqlError>().Any(error => IsNormalizedEmailConflict(error.Number, error.Message));
    internal static bool IsNormalizedEmailConflict(int errorNumber, string message) =>
        IsIndexConflict(errorNumber, message, NormalizedEmailIndexName);
    private static bool IsIndexConflict(int errorNumber, string message, string indexName) =>
        errorNumber is 2601 or 2627
        && message.Contains(indexName, StringComparison.OrdinalIgnoreCase);
    private static ProspectResponse Read(SqlDataReader r)=>new(r.GetInt64(0),r.GetString(1),r.GetString(2),r.GetString(3),r.IsDBNull(4)?null:r.GetString(4),r.IsDBNull(5)?null:r.GetString(5),r.IsDBNull(6)?null:r.GetString(6),r.IsDBNull(7)?null:r.GetString(7),r.IsDBNull(8)?null:r.GetString(8),r.GetString(9),r.GetFieldValue<DateTimeOffset>(10),r.GetFieldValue<DateTimeOffset>(11),r.IsDBNull(12)?null:r.GetString(12),r.IsDBNull(13)?null:r.GetString(13),r.IsDBNull(14)?null:r.GetGuid(14));
}

public sealed class ProspectEmailAlreadyExistsException(string normalizedEmail, Exception innerException)
    : Exception("A prospect with this email already exists.", innerException)
{
    public string NormalizedEmail { get; } = normalizedEmail;
}

public sealed class ProspectEmailSuppressedException(string normalizedEmail, Exception innerException)
    : Exception("This email is suppressed.", innerException)
{
    public string NormalizedEmail { get; } = normalizedEmail;
}

public sealed record NormalizedEmailMatches(
    IReadOnlySet<string> ExistingProspectEmails,
    IReadOnlySet<string> SuppressedEmails);
