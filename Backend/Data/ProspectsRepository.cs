using Backend.Contracts;
using Microsoft.Data.SqlClient;
using System.Data;
using System.Text.Json;
using Backend.Security;
using Backend.Services;

namespace Backend.Data;

public sealed class ProspectsRepository(SqlConnectionFactory factory, ILogger<ProspectsRepository> logger, ITenantContextAccessor tenantAccessor)
{
    private const string IdempotencyIndexName = "UX_prospects_idempotency_key";
    private const string NormalizedEmailIndexName = "UX_prospects_normalized_email";
    private const string Columns = "id,display_id,name,type,phone,email,address,website,zipcode,status,created_at,updated_at,email_subject,email_body,source_job_id,latitude,longitude,custom_fields";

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
            INSERT INTO lead_management.prospects(company_id,owner_user_id,name,type,phone,email,normalized_email,address,website,zipcode,status,idempotency_key,source_job_id,latitude,longitude)
            VALUES(@companyId,COALESCE((SELECT owner_user_id FROM lead_scraper.jobs WHERE company_id=@companyId AND id=@sourceJobId),@requestingUserId),@name,@type,NULLIF(LTRIM(RTRIM(@phone)),''),@email,@normalizedEmail,NULLIF(LTRIM(RTRIM(@address)),''),NULLIF(LTRIM(RTRIM(@website)),''),NULLIF(LTRIM(RTRIM(@zipcode)),''),@status,@idempotencyKey,@sourceJobId,@latitude,@longitude);
            SELECT id,display_id,name,type,phone,email,address,website,zipcode,status,created_at,updated_at,email_subject,email_body,source_job_id,latitude,longitude,custom_fields FROM lead_management.prospects WHERE company_id=@companyId AND id=CONVERT(bigint,SCOPE_IDENTITY());
            """;
        try
        {
            await using var c=factory.CreateConnection(); await c.OpenAsync(token);
            await using var transaction = (SqlTransaction)await c.BeginTransactionAsync(IsolationLevel.Serializable, token);
            await using var cmd=new SqlCommand(sql,c,transaction);
            Add(cmd,"@companyId",tenant.CompanyId); Add(cmd,"@requestingUserId",tenant.UserId); Add(cmd,"@actor",actor); Add(cmd,"@name",request.Name.Trim()); Add(cmd,"@type",request.Type.Trim()); Add(cmd,"@phone",request.Phone); Add(cmd,"@email",normalizedEmail); Add(cmd,"@address",request.Address); Add(cmd,"@website",request.Website); Add(cmd,"@zipcode",request.Zipcode); Add(cmd,"@status",request.Status?.Trim() ?? "Queued");
            cmd.Parameters.Add("@normalizedEmail", SqlDbType.VarChar, 320).Value = (object?)normalizedEmail ?? DBNull.Value;
            cmd.Parameters.Add("@idempotencyKey", SqlDbType.VarChar, 128).Value = (object?)idempotencyKey ?? DBNull.Value;
            cmd.Parameters.Add("@sourceJobId", SqlDbType.UniqueIdentifier).Value = (object?)request.SourceJobId ?? DBNull.Value;
            cmd.Parameters.Add("@latitude", SqlDbType.Float).Value = (object?)request.Latitude ?? DBNull.Value;
            cmd.Parameters.Add("@longitude", SqlDbType.Float).Value = (object?)request.Longitude ?? DBNull.Value;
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

    public async Task<ProspectResponse?> GetByNormalizedEmailAsync(string normalizedEmail, CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand($"SELECT {Columns} FROM lead_management.prospects WHERE company_id=@companyId AND normalized_email=@normalizedEmail", connection);
        Add(command, "@companyId", tenant.CompanyId);
        command.Parameters.Add("@normalizedEmail", SqlDbType.VarChar, 320).Value = normalizedEmail;
        await using var reader = await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token) ? Read(reader) : null;
    }

    public async Task MergeCustomFieldsAsync(
        long prospectId,
        IReadOnlyDictionary<string,string> customFields,
        CancellationToken token)
    {
        if (customFields.Count == 0) return;
        var tenant=tenantAccessor.RequireCurrent();
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(IsolationLevel.Serializable,token);
        try
        {
            var merged=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
            await using(var read=new SqlCommand("SELECT custom_fields FROM lead_management.prospects WITH(UPDLOCK,HOLDLOCK) WHERE company_id=@companyId AND id=@id;",connection,transaction))
            {
                Add(read,"@companyId",tenant.CompanyId);Add(read,"@id",prospectId);
                var current=await read.ExecuteScalarAsync(token);
                if(current is string json)
                    foreach(var field in DeserializeCustomFields(json))merged[field.Key]=field.Value;
            }
            foreach(var field in customFields)merged[field.Key]=field.Value;
            await using var update=new SqlCommand("UPDATE lead_management.prospects SET custom_fields=@customFields,updated_at=SYSUTCDATETIME() WHERE company_id=@companyId AND id=@id;",connection,transaction);
            Add(update,"@companyId",tenant.CompanyId);Add(update,"@id",prospectId);
            update.Parameters.Add("@customFields",SqlDbType.NVarChar,-1).Value=JsonSerializer.Serialize(merged);
            await update.ExecuteNonQueryAsync(token);
            await transaction.CommitAsync(token);
        }
        catch{await transaction.RollbackAsync(CancellationToken.None);throw;}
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
        var tenant=tenantAccessor.RequireCurrent(); var sql=$"""EXEC sys.sp_set_session_context @key=N'app.actor', @value=@actor; UPDATE lead_management.prospects SET status=@status,updated_at=SYSUTCDATETIME() WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id AND (status=@status OR @status IN('Converted','Removed') OR (status='Queued' AND @status='Email Sent') OR (status='Email Sent' AND @status='Email Opened')); SELECT {Columns} FROM lead_management.prospects WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id;""";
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

    public async Task<ProspectOverviewResponse> GetOverviewAsync(
        DateOnly? createdFrom,
        DateOnly? createdTo,
        int timezoneOffsetMinutes,
        Guid? ownerUserId,
        CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        var from = createdFrom?.ToDateTime(TimeOnly.MinValue);
        var to = createdTo?.ToDateTime(TimeOnly.MinValue);

        try
        {
            return await QueryAsync();
        }
        catch (SqlException ex) when (ex.IsTransient && !token.IsCancellationRequested)
        {
            logger.LogWarning(ex, "SQL Server connection interrupted while loading the Overview; retrying once.");
            await Task.Delay(150, token);
            return await QueryAsync();
        }

        async Task<ProspectOverviewResponse> QueryAsync()
        {
            const string sql = """
                SET NOCOUNT ON;
                DECLARE @rangeFrom datetime2 = DATEADD(minute,@timezoneOffsetMinutes,@createdFrom);
                DECLARE @rangeTo datetime2 = DATEADD(minute,@timezoneOffsetMinutes,DATEADD(day,1,@createdTo));

                SELECT
                    COUNT_BIG(*) AS total_count,
                    COUNT_BIG(CASE WHEN status='Queued' THEN 1 END) AS queued_count,
                    COUNT_BIG(CASE WHEN status='Email Sent' THEN 1 END) AS sent_count,
                    COUNT_BIG(CASE WHEN status='Email Opened' THEN 1 END) AS opened_count,
                    (SELECT COUNT_BIG(*)
                     FROM lead_management.campaign_messages message
                     INNER JOIN lead_management.campaigns campaign ON campaign.company_id=message.company_id AND campaign.id=message.campaign_id
                     WHERE message.company_id=@companyId
                       AND (@ownerUserId IS NULL OR campaign.owner_user_id=@ownerUserId)
                       AND message.status='sent'
                       AND message.sent_at>=@rangeFrom AND message.sent_at<@rangeTo) AS campaign_sent_count,
                    (SELECT COUNT_BIG(*)
                     FROM lead_management.campaign_tracking_events tracking
                     INNER JOIN lead_management.campaigns campaign ON campaign.company_id=tracking.company_id AND campaign.id=tracking.campaign_id
                     WHERE tracking.company_id=@companyId
                       AND (@ownerUserId IS NULL OR campaign.owner_user_id=@ownerUserId)
                       AND tracking.event_type='open'
                       AND tracking.occurred_at>=@rangeFrom AND tracking.occurred_at<@rangeTo) AS campaign_open_count,
                    (SELECT COUNT_BIG(*)
                     FROM lead_management.campaign_enrollments enrollment
                     INNER JOIN lead_management.campaigns campaign ON campaign.company_id=enrollment.company_id AND campaign.id=enrollment.campaign_id
                     WHERE enrollment.company_id=@companyId
                       AND (@ownerUserId IS NULL OR campaign.owner_user_id=@ownerUserId)
                       AND enrollment.status='replied'
                       AND enrollment.completed_at>=@rangeFrom AND enrollment.completed_at<@rangeTo) AS campaign_reply_count
                FROM lead_management.prospects
                WHERE company_id=@companyId
                  AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId)
                  AND email_opted_out=0
                  AND (@rangeFrom IS NULL OR created_at>=@rangeFrom)
                  AND (@rangeTo IS NULL OR created_at<@rangeTo);

                SELECT
                    activity_date,
                    SUM(prospect_count) AS prospect_count,
                    SUM(sent_count) AS sent_count,
                    SUM(opened_count) AS opened_count
                FROM (
                    SELECT
                        CONVERT(date, DATEADD(minute,-@timezoneOffsetMinutes,created_at)) AS activity_date,
                        COUNT_BIG(*) AS prospect_count,
                        CONVERT(bigint, 0) AS sent_count,
                        CONVERT(bigint, 0) AS opened_count
                    FROM lead_management.prospects
                    WHERE company_id=@companyId
                      AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId)
                      AND email_opted_out=0
                      AND (@rangeFrom IS NULL OR created_at>=@rangeFrom)
                      AND (@rangeTo IS NULL OR created_at<@rangeTo)
                    GROUP BY CONVERT(date, DATEADD(minute,-@timezoneOffsetMinutes,created_at))

                    UNION ALL

                    SELECT
                        CONVERT(date, DATEADD(minute,-@timezoneOffsetMinutes,activity.created_at)) AS activity_date,
                        CONVERT(bigint, 0) AS prospect_count,
                        COUNT_BIG(CASE WHEN activity.new_status='Email Sent' THEN 1 END) AS sent_count,
                        COUNT_BIG(CASE WHEN activity.new_status='Email Opened' THEN 1 END) AS opened_count
                    FROM lead_management.activity_logs activity
                    INNER JOIN lead_management.prospects prospect
                        ON prospect.company_id=activity.company_id AND prospect.id=activity.prospect_id
                    WHERE activity.company_id=@companyId
                      AND (@ownerUserId IS NULL OR prospect.owner_user_id=@ownerUserId)
                      AND prospect.email_opted_out=0
                      AND activity.event_type='prospect_status_changed'
                      AND activity.new_status IN ('Email Sent','Email Opened')
                      AND (@rangeFrom IS NULL OR activity.created_at>=@rangeFrom)
                      AND (@rangeTo IS NULL OR activity.created_at<@rangeTo)
                    GROUP BY CONVERT(date, DATEADD(minute,-@timezoneOffsetMinutes,activity.created_at))
                ) AS activity
                GROUP BY activity_date
                ORDER BY activity_date;

                SELECT TOP (@limit)
                    id,name,type,zipcode,status,created_at,updated_at
                FROM lead_management.prospects
                WHERE company_id=@companyId
                  AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId)
                  AND email_opted_out=0
                  AND (@rangeFrom IS NULL OR created_at>=@rangeFrom)
                  AND (@rangeTo IS NULL OR created_at<@rangeTo)
                ORDER BY created_at DESC,id DESC;

                SELECT TOP (@limit)
                    id,name,type,status,COALESCE(zipcode,''),address,website,latitude,longitude
                FROM lead_management.prospects
                WHERE company_id=@companyId
                  AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId)
                  AND email_opted_out=0
                  AND (@rangeFrom IS NULL OR created_at>=@rangeFrom)
                  AND (@rangeTo IS NULL OR created_at<@rangeTo)
                  AND latitude IS NOT NULL
                  AND longitude IS NOT NULL
                ORDER BY created_at DESC,id DESC;

                SELECT COUNT_BIG(*) - CASE
                    WHEN COUNT_BIG(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL THEN 1 END)>@limit THEN @limit
                    ELSE COUNT_BIG(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL THEN 1 END)
                END
                FROM lead_management.prospects
                WHERE company_id=@companyId
                  AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId)
                  AND email_opted_out=0
                  AND (@rangeFrom IS NULL OR created_at>=@rangeFrom)
                  AND (@rangeTo IS NULL OR created_at<@rangeTo);

                SELECT
                    industry.label,
                    COUNT_BIG(*) AS value
                FROM lead_management.prospects AS prospect
                CROSS APPLY (
                    SELECT LOWER(LTRIM(RTRIM(REPLACE(COALESCE(prospect.type,''),'_',' ')))) AS value
                ) AS normalized
                CROSS APPLY (
                    SELECT CASE
                        WHEN normalized.value IN (
                            'energy broker','energy brokers','energy brokerage','energy brokerages',
                            'energy brokerage company','energy brokerage companies'
                        ) THEN 'Energy Broker'
                        WHEN normalized.value IN ('insurance agency','insurance agencies') THEN 'Insurance Agency'
                        WHEN normalized.value IN ('real estate agency','real estate agencies') THEN 'Real Estate Agency'
                        WHEN normalized.value IN (
                            '','undefined','unknown','other','consultant','consultants','service','services',
                            'point of interest','general contractor','finance','establishment'
                        ) THEN 'Other / Unclassified'
                        ELSE LTRIM(RTRIM(prospect.type))
                    END AS label
                ) AS industry
                WHERE prospect.company_id=@companyId
                  AND (@ownerUserId IS NULL OR prospect.owner_user_id=@ownerUserId)
                  AND prospect.email_opted_out=0
                  AND (@rangeFrom IS NULL OR prospect.created_at>=@rangeFrom)
                  AND (@rangeTo IS NULL OR prospect.created_at<@rangeTo)
                GROUP BY industry.label
                ORDER BY COUNT_BIG(*) DESC, industry.label;

                SELECT
                    city.city_label AS label,
                    COUNT_BIG(*) AS value
                FROM lead_management.prospects
                CROSS APPLY (
                    SELECT REPLACE(REPLACE(LTRIM(RTRIM(COALESCE(address,''))),'.',''),',','.') AS address_parts
                ) AS parsed
                CROSS APPLY (
                    SELECT
                        CASE
                            WHEN LOWER(PARSENAME(parsed.address_parts,1)) IN ('us','usa','united states')
                                THEN PARSENAME(parsed.address_parts,2)
                            ELSE PARSENAME(parsed.address_parts,1)
                        END AS state_zip,
                        CASE
                            WHEN LOWER(PARSENAME(parsed.address_parts,1)) IN ('us','usa','united states')
                                THEN PARSENAME(parsed.address_parts,3)
                            ELSE PARSENAME(parsed.address_parts,2)
                        END AS city_name
                ) AS address_parts
                CROSS APPLY (
                    SELECT
                        NULLIF(LTRIM(RTRIM(address_parts.city_name)),'') AS city_name,
                        NULLIF(LEFT(LTRIM(RTRIM(address_parts.state_zip)),2),'') AS state_code
                ) AS normalized
                CROSS APPLY (
                    SELECT normalized.city_name +
                        CASE WHEN normalized.state_code IS NULL THEN '' ELSE ', ' + normalized.state_code END AS city_label
                ) AS city
                WHERE company_id=@companyId
                  AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId)
                  AND email_opted_out=0
                  AND (@rangeFrom IS NULL OR created_at>=@rangeFrom)
                  AND (@rangeTo IS NULL OR created_at<@rangeTo)
                  AND normalized.city_name IS NOT NULL
                GROUP BY city.city_label
                ORDER BY COUNT_BIG(*) DESC, label;
                """;

            await using var connection = factory.CreateConnection();
            await connection.OpenAsync(token);
            await using var command = new SqlCommand(sql, connection);
            Add(command, "@companyId", tenant.CompanyId);
            Add(command, "@ownerUserId", tenant.ResolveOwnerUserId(ownerUserId));
            Add(command, "@createdFrom", from);
            Add(command, "@createdTo", to);
            Add(command, "@timezoneOffsetMinutes", timezoneOffsetMinutes);
            Add(command, "@limit", 1000);
            await using var reader = await command.ExecuteReaderAsync(token);
            if (!await reader.ReadAsync(token))
                throw new InvalidOperationException("SQL Server did not return Overview summary data.");

            var totalCount = reader.GetInt64(0);
            var queuedCount = reader.GetInt64(1);
            var sentCount = reader.GetInt64(2);
            var openedCount = reader.GetInt64(3);
            var campaignSentCount = reader.GetInt64(4);
            var campaignOpenCount = reader.GetInt64(5);
            var campaignReplyCount = reader.GetInt64(6);

            if (!await reader.NextResultAsync(token))
                throw new InvalidOperationException("SQL Server did not return Overview activity.");
            var activity = new List<OverviewActivityResponse>();
            while (await reader.ReadAsync(token))
            {
                activity.Add(new(
                    DateOnly.FromDateTime(reader.GetDateTime(0)),
                    reader.GetInt64(1),
                    reader.GetInt64(2),
                    reader.GetInt64(3)));
            }

            if (!await reader.NextResultAsync(token))
                throw new InvalidOperationException("SQL Server did not return Overview prospects.");
            var prospects = new List<OverviewProspectResponse>();
            while (await reader.ReadAsync(token))
            {
                prospects.Add(new(
                    reader.GetInt64(0),
                    reader.GetString(1),
                    reader.GetString(2),
                    reader.IsDBNull(3) ? null : reader.GetString(3),
                    reader.GetString(4),
                    reader.GetFieldValue<DateTimeOffset>(5),
                    reader.GetFieldValue<DateTimeOffset>(6)));
            }

            if (!await reader.NextResultAsync(token))
                throw new InvalidOperationException("SQL Server did not return Overview map data.");
            var mapPoints = new List<ProspectMapPointResponse>();
            while (await reader.ReadAsync(token))
            {
                mapPoints.Add(new(
                    reader.GetInt64(0),
                    reader.GetString(1),
                    reader.GetString(2),
                    reader.GetString(3),
                    reader.GetString(4),
                    reader.IsDBNull(5) ? null : reader.GetString(5),
                    reader.IsDBNull(6) ? null : reader.GetString(6),
                    reader.GetDouble(7),
                    reader.GetDouble(8)));
            }

            if (!await reader.NextResultAsync(token) || !await reader.ReadAsync(token))
                throw new InvalidOperationException("SQL Server did not return Overview map omission data.");

            var omittedCount = checked((int)reader.GetInt64(0));

            if (!await reader.NextResultAsync(token))
                throw new InvalidOperationException("SQL Server did not return Overview category data.");
            var categories = new List<OverviewRankingResponse>();
            while (await reader.ReadAsync(token))
            {
                categories.Add(new(reader.GetString(0), reader.GetInt64(1)));
            }

            if (!await reader.NextResultAsync(token))
                throw new InvalidOperationException("SQL Server did not return Overview city data.");
            var cities = new List<OverviewRankingResponse>();
            while (await reader.ReadAsync(token))
            {
                cities.Add(new(reader.GetString(0), reader.GetInt64(1)));
            }

            return new(
                prospects,
                activity,
                totalCount,
                queuedCount,
                sentCount,
                openedCount,
                campaignSentCount,
                campaignOpenCount,
                campaignReplyCount,
                mapPoints,
                omittedCount,
                categories,
                cities);
        }
    }

    public async Task<ProspectResponse?> PrepareEmailAsync(long id,string subject,string body,Guid trackingToken,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent(); var sql=$"""UPDATE lead_management.prospects SET email_subject=@subject,email_body=@body,email_tracking_token=@trackingToken,updated_at=SYSUTCDATETIME() WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id AND status='Queued'; SELECT {Columns} FROM lead_management.prospects WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId) AND id=@id;""";
        await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c); AddTenant(cmd,tenant); Add(cmd,"@id",id); Add(cmd,"@subject",subject); Add(cmd,"@body",body); Add(cmd,"@trackingToken",trackingToken); await using var r=await cmd.ExecuteReaderAsync(token);
        return await r.ReadAsync(token)?Read(r):null;
    }

    public async Task<ProspectResponse?> MarkOpenedAsync(Guid trackingToken,CancellationToken token)
    {
        var sql=$"""EXEC sys.sp_set_session_context @key=N'app.actor', @value=N'Email tracking'; UPDATE lead_management.prospects SET status='Email Opened',opened_at=COALESCE(opened_at,SYSUTCDATETIME()),updated_at=SYSUTCDATETIME() WHERE email_tracking_token=@trackingToken AND status='Email Sent'; SELECT {Columns} FROM lead_management.prospects WHERE email_tracking_token=@trackingToken;""";
        await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(sql,c); Add(cmd,"@trackingToken",trackingToken); await using var r=await cmd.ExecuteReaderAsync(token);
        return await r.ReadAsync(token)?Read(r):null;
    }

    public async Task<CampaignAudienceOptionsResponse> GetCampaignAudienceOptionsAsync(
        CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        const string sql = """
            WITH classified AS (
                SELECT p.type,
                    CASE
                        WHEN p.normalized_email IS NULL OR LTRIM(RTRIM(p.normalized_email))='' THEN 'invalid'
                        WHEN p.email_opted_out=1 OR EXISTS (
                            SELECT 1 FROM lead_management.unsubscribe_emails suppression
                            WHERE suppression.company_id=p.company_id
                              AND suppression.email=p.normalized_email COLLATE DATABASE_DEFAULT
                              AND suppression.resubscribed_at IS NULL
                        ) THEN 'unsubscribed'
                        WHEN EXISTS (
                            SELECT 1 FROM lead_management.campaign_enrollments enrollment
                            WHERE enrollment.company_id=p.company_id
                              AND enrollment.prospect_id=p.id
                              AND enrollment.status='active'
                        ) THEN 'already_enrolled'
                        ELSE 'eligible'
                    END AS eligibility
                FROM lead_management.prospects p
                WHERE p.company_id=@companyId
                  AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId)
            )
            SELECT
                COUNT_BIG(CASE WHEN eligibility='eligible' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='invalid' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='unsubscribed' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='already_enrolled' THEN 1 END)
            FROM classified;

            WITH eligible AS (
                SELECT p.type
                FROM lead_management.prospects p
                WHERE p.company_id=@companyId
                  AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId)
                  AND p.normalized_email IS NOT NULL
                  AND LTRIM(RTRIM(p.normalized_email))<>''
                  AND p.email_opted_out=0
                  AND NOT EXISTS (
                      SELECT 1 FROM lead_management.unsubscribe_emails suppression
                      WHERE suppression.company_id=p.company_id
                        AND suppression.email=p.normalized_email COLLATE DATABASE_DEFAULT
                        AND suppression.resubscribed_at IS NULL
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM lead_management.campaign_enrollments enrollment
                      WHERE enrollment.company_id=p.company_id
                        AND enrollment.prospect_id=p.id
                        AND enrollment.status='active'
                  )
            )
            SELECT type,COUNT_BIG(*)
            FROM eligible
            GROUP BY type
            ORDER BY type;

            WITH classified_batches AS (
                SELECT p.source_job_id,p.created_at,
                    CASE
                        WHEN p.normalized_email IS NULL OR LTRIM(RTRIM(p.normalized_email))='' THEN 'invalid'
                        WHEN p.email_opted_out=1 OR EXISTS (
                            SELECT 1 FROM lead_management.unsubscribe_emails suppression
                            WHERE suppression.company_id=p.company_id
                              AND suppression.email=p.normalized_email COLLATE DATABASE_DEFAULT
                              AND suppression.resubscribed_at IS NULL
                        ) THEN 'unsubscribed'
                        WHEN EXISTS (
                            SELECT 1 FROM lead_management.campaign_enrollments enrollment
                            WHERE enrollment.company_id=p.company_id
                              AND enrollment.prospect_id=p.id
                              AND enrollment.status='active'
                        ) THEN 'already_enrolled'
                        ELSE 'eligible'
                    END eligibility
                FROM lead_management.prospects p
                WHERE p.company_id=@companyId
                  AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId)
                  AND p.source_job_id IS NOT NULL
            )
            SELECT batch.source_job_id,
                   COALESCE(job.created_at,CONVERT(datetime2,MIN(batch.created_at))),
                   COALESCE(job.status,'completed'),
                   COALESCE(job.business_types,'[]'),
                   COALESCE(job.requested_zip_codes,'[]'),
                   COUNT_BIG(CASE WHEN batch.eligibility='eligible' THEN 1 END),
                   COUNT_BIG(*)
            FROM classified_batches batch
            LEFT JOIN lead_scraper.jobs job
              ON job.company_id=@companyId AND job.id=batch.source_job_id
            GROUP BY batch.source_job_id,job.created_at,job.status,job.business_types,job.requested_zip_codes
            ORDER BY COALESCE(job.created_at,CONVERT(datetime2,MIN(batch.created_at))) DESC;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        Add(command, "@companyId", tenant.CompanyId);
        Add(command, "@ownerUserId", tenant.OwnerUserIdFilter);
        await using var reader = await command.ExecuteReaderAsync(token);
        if (!await reader.ReadAsync(token))
            throw new InvalidOperationException("SQL Server did not return campaign audience options.");

        var eligible = reader.GetInt64(0);
        var exclusions = new CampaignAudienceExclusionsResponse(
            reader.GetInt64(1), reader.GetInt64(2), reader.GetInt64(3));
        if (!await reader.NextResultAsync(token))
            throw new InvalidOperationException("SQL Server did not return campaign audience categories.");
        var categories = new List<CampaignAudienceCategoryResponse>();
        while (await reader.ReadAsync(token))
            categories.Add(new(reader.GetString(0), reader.GetInt64(1)));
        if (!await reader.NextResultAsync(token))
            throw new InvalidOperationException("SQL Server did not return Prospect Finder batches.");
        var batches = new List<CampaignAudienceBatchResponse>();
        while (await reader.ReadAsync(token))
        {
            var createdAt = new DateTimeOffset(
                DateTime.SpecifyKind(reader.GetDateTime(1), DateTimeKind.Utc));
            var batchCategories = DeserializeStringList(reader.GetString(3));
            var zipCodes = DeserializeStringList(reader.GetString(4));
            batches.Add(new(
                reader.GetGuid(0),
                CampaignBatchName(batchCategories, zipCodes, createdAt),
                createdAt,
                reader.GetString(2),
                reader.GetInt64(5),
                reader.GetInt64(6),
                batchCategories,
                zipCodes));
        }
        return new(eligible, exclusions, categories, batches);
    }

    public async Task<CampaignAudiencePreviewResponse> PreviewCampaignAudienceAsync(
        CampaignAudienceFilters filters,
        CancellationToken token)
    {
        var tenant = tenantAccessor.RequireCurrent();
        const string sql = """
            SELECT p.id,p.display_id,p.name,p.type,p.normalized_email,p.address,p.zipcode,p.status,p.created_at,p.source_job_id,p.custom_fields,
                    CASE
                        WHEN p.normalized_email IS NULL OR LTRIM(RTRIM(p.normalized_email))='' THEN 'invalid'
                        WHEN p.email_opted_out=1 OR EXISTS (
                            SELECT 1 FROM lead_management.unsubscribe_emails suppression
                            WHERE suppression.company_id=p.company_id
                              AND suppression.email=p.normalized_email COLLATE DATABASE_DEFAULT
                              AND suppression.resubscribed_at IS NULL
                        ) THEN 'unsubscribed'
                        WHEN EXISTS (
                            SELECT 1 FROM lead_management.campaign_enrollments enrollment
                            WHERE enrollment.company_id=p.company_id
                              AND enrollment.prospect_id=p.id
                              AND enrollment.status='active'
                        ) THEN 'already_enrolled'
                        ELSE 'eligible'
                    END AS eligibility
            INTO #campaign_audience
                FROM lead_management.prospects p
                WHERE p.company_id=@companyId
                  AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId)
                  AND (@status IS NULL OR p.status=@status)
                  AND ((@types IS NULL AND (@type IS NULL OR p.type=@type))
                    OR (@types IS NOT NULL AND p.type IN (SELECT [value] FROM OPENJSON(@types))))
                  AND (@prospectIds IS NULL OR p.id IN (SELECT CONVERT(bigint,[value]) FROM OPENJSON(@prospectIds)))
                  AND (@search IS NULL
                    OR (@field='all' AND (
                        p.name LIKE @search OR p.normalized_email LIKE @search
                        OR p.phone LIKE @search OR p.type LIKE @search
                        OR p.address LIKE @search OR p.zipcode LIKE @search))
                    OR (@field='id' AND (
                        p.display_id LIKE @search OR CONVERT(varchar(30),p.id) LIKE @search))
                    OR (@field='name' AND p.name LIKE @search)
                    OR (@field='zipcode' AND p.zipcode LIKE @search)
                    OR (@field='email' AND p.normalized_email=@search))
                  AND (@createdFrom IS NULL OR p.created_at>=@createdFrom)
                  AND (@createdTo IS NULL OR p.created_at<DATEADD(day,1,@createdTo))
                  AND (@updatedFrom IS NULL OR p.updated_at>=@updatedFrom)
                  AND (@updatedTo IS NULL OR p.updated_at<DATEADD(day,1,@updatedTo));

            SELECT
                COUNT_BIG(CASE WHEN eligibility='eligible' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='invalid' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='unsubscribed' THEN 1 END),
                COUNT_BIG(CASE WHEN eligibility='already_enrolled' THEN 1 END)
            FROM #campaign_audience;

            SELECT id,display_id,name,type,normalized_email,address,zipcode,status,source_job_id,custom_fields
            FROM #campaign_audience
            WHERE eligibility='eligible'
            ORDER BY created_at DESC,id DESC;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        AddCampaignAudienceParameters(command, tenant, filters);
        await using var reader = await command.ExecuteReaderAsync(token);
        if (!await reader.ReadAsync(token))
            throw new InvalidOperationException("SQL Server did not return a campaign audience preview.");

        var eligible = reader.GetInt64(0);
        var exclusions = new CampaignAudienceExclusionsResponse(
            reader.GetInt64(1), reader.GetInt64(2), reader.GetInt64(3));
        if (!await reader.NextResultAsync(token))
            throw new InvalidOperationException("SQL Server did not return campaign audience prospects.");
        var prospects = new List<CampaignAudienceProspectResponse>();
        while (await reader.ReadAsync(token))
            prospects.Add(new(
                reader.GetInt64(0), reader.GetString(1), reader.GetString(2),
                reader.GetString(3), reader.GetString(4),
                reader.IsDBNull(5) ? null : reader.GetString(5),
                reader.IsDBNull(6) ? null : reader.GetString(6),
                reader.GetString(7),
                reader.IsDBNull(8) ? null : reader.GetGuid(8),
                reader.IsDBNull(9) ? null : DeserializeCustomFields(reader.GetString(9))));
        return new(eligible, exclusions, prospects);
    }

    private static IReadOnlyList<string> DeserializeStringList(string json)
    {
        try
        {
            return JsonSerializer.Deserialize<string[]>(json)
                ?.Where(value => !string.IsNullOrWhiteSpace(value))
                .Select(value => value.Trim())
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .ToArray() ?? [];
        }
        catch (JsonException)
        {
            return [];
        }
    }

    private static string CampaignBatchName(
        IReadOnlyList<string> categories,
        IReadOnlyList<string> zipCodes,
        DateTimeOffset createdAt)
    {
        static string Summary(IReadOnlyList<string> values, string fallback) =>
            values.Count switch
            {
                0 => fallback,
                1 => values[0],
                2 => string.Join(" + ", values),
                _ => $"{values[0]} + {values.Count - 1} more"
            };

        return $"{Summary(categories, "All categories")} · " +
               $"{Summary(zipCodes, "All locations")} · {createdAt:MMM d, yyyy}";
    }

    public async Task<(IReadOnlyList<ProspectResponse> Items,long TotalCount,long AvailableTotalCount,long FollowUpNeededCount,long NoResponseCount,long EngagedOpenedCount,long RepliesToHandleCount,IReadOnlyList<string> CustomFieldColumns)> GetPageAsync(int page,int pageSize,string? status,string? type,string searchField,string? search,DateOnly? createdFrom,DateOnly? createdTo,DateOnly? updatedFrom,DateOnly? updatedTo,string? kpi,Guid? ownerUserId,CancellationToken token)
    {
        const string sql="""
            SELECT p.id,p.display_id,p.name,p.type,p.phone,p.email,p.address,p.website,p.zipcode,p.status,p.created_at,p.updated_at,
                   COALESCE(sent.sent_subject,p.email_subject),COALESCE(sent.sent_html_body,p.email_body),p.source_job_id,p.latitude,p.longitude,p.custom_fields,COUNT_BIG(*) OVER()
            FROM lead_management.prospects p
            OUTER APPLY (SELECT TOP (1) message.sent_subject,message.sent_html_body
                         FROM lead_management.campaign_messages message
                         JOIN lead_management.campaign_enrollments enrollment ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
                         WHERE message.company_id=p.company_id AND enrollment.prospect_id=p.id AND message.status='sent'
                         ORDER BY message.sent_at DESC,message.id DESC) sent
            WHERE p.company_id=@companyId AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId) AND p.email_opted_out=0 AND (@status IS NULL OR p.status=@status) AND (@type IS NULL OR p.type=@type)
              AND (@search IS NULL OR (@field='all' AND (p.name LIKE @search OR p.normalized_email LIKE @search OR p.phone LIKE @search OR p.type LIKE @search OR p.address LIKE @search OR p.website LIKE @search OR p.zipcode LIKE @search OR p.display_id LIKE @search OR CONVERT(varchar(30),p.id) LIKE @search)) OR (@field='id' AND (p.display_id LIKE @search OR CONVERT(varchar(30),p.id) LIKE @search)) OR (@field='name' AND p.name LIKE @search) OR (@field='zipcode' AND p.zipcode LIKE @search) OR (@field='email' AND p.normalized_email=@search))
              AND (@cf IS NULL OR p.created_at>=@cf) AND (@ct IS NULL OR p.created_at<DATEADD(day,1,@ct)) AND (@uf IS NULL OR p.updated_at>=@uf) AND (@ut IS NULL OR p.updated_at<DATEADD(day,1,@ut))
              AND (@kpi IS NULL OR (@kpi='queued' AND p.status='Queued') OR (@kpi='sent' AND p.status IN('Email Sent','Email Opened')) OR (@kpi='opened' AND p.status='Email Opened')
                OR (@kpi='replied' AND EXISTS(SELECT 1 FROM lead_management.campaign_enrollments reply
                    WHERE reply.company_id=p.company_id AND reply.prospect_id=p.id AND reply.status='replied')))
            ORDER BY p.created_at DESC,p.id DESC OFFSET ((@page-1)*@size) ROWS FETCH NEXT @size ROWS ONLY;

            SELECT COUNT_BIG(CASE WHEN p.status='Queued' THEN 1 END),
                   COUNT_BIG(CASE WHEN p.status IN('Email Sent','Email Opened') THEN 1 END),
                   COUNT_BIG(CASE WHEN p.status='Email Opened' THEN 1 END),
                   COUNT_BIG(CASE WHEN replies.has_reply=1 THEN 1 END),
                   (SELECT COUNT_BIG(*) FROM lead_management.prospects available
                    WHERE available.company_id=@companyId AND (@ownerUserId IS NULL OR available.owner_user_id=@ownerUserId)
                      AND available.email_opted_out=0)
            FROM lead_management.prospects p
            OUTER APPLY (SELECT TOP (1) CONVERT(bit,1) AS has_reply
                         FROM lead_management.campaign_enrollments reply
                         WHERE reply.company_id=p.company_id AND reply.prospect_id=p.id AND reply.status='replied') replies
            WHERE p.company_id=@companyId AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId) AND p.email_opted_out=0
              AND (@cf IS NULL OR p.created_at>=@cf) AND (@ct IS NULL OR p.created_at<DATEADD(day,1,@ct))
              AND (@uf IS NULL OR p.updated_at>=@uf) AND (@ut IS NULL OR p.updated_at<DATEADD(day,1,@ut));

            SELECT DISTINCT fields.[key]
            FROM lead_management.prospects p
            CROSS APPLY OPENJSON(p.custom_fields) fields
            WHERE p.company_id=@companyId AND p.custom_fields IS NOT NULL
              AND (@ownerUserId IS NULL OR p.owner_user_id=@ownerUserId)
            ORDER BY fields.[key];
            """;
        var tenant=tenantAccessor.RequireCurrent(); try { return await Page(sql); } catch(SqlException ex) when(ex.IsTransient && !token.IsCancellationRequested) { logger.LogWarning(ex,"SQL Server connection interrupted; retrying once."); await Task.Delay(150,token); return await Page(sql); }
        async Task<(IReadOnlyList<ProspectResponse>,long,long,long,long,long,long,IReadOnlyList<string>)> Page(string query){ await using var c=factory.CreateConnection(); await c.OpenAsync(token); await using var cmd=new SqlCommand(query,c); Add(cmd,"@companyId",tenant.CompanyId);Add(cmd,"@ownerUserId",tenant.ResolveOwnerUserId(ownerUserId));Add(cmd,"@page",page);Add(cmd,"@size",pageSize);Add(cmd,"@status",status);Add(cmd,"@type",type);Add(cmd,"@field",searchField);Add(cmd,"@search",string.IsNullOrWhiteSpace(search)?null:searchField=="email"?search:$"%{search}%");Add(cmd,"@cf",createdFrom?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@ct",createdTo?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@uf",updatedFrom?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@ut",updatedTo?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@kpi",kpi); var items=new List<ProspectResponse>();var customFieldColumns=new List<string>();long total=0,availableTotal=0,followUp=0,noResponse=0,engaged=0,replies=0;await using var r=await cmd.ExecuteReaderAsync(token);while(await r.ReadAsync(token)){total=r.GetInt64(18);var item=Read(r);var mergedBody=ProspectEmailTemplate.Merge(item.EmailBody??string.Empty,item);items.Add(item with { EmailSubject=ProspectEmailTemplate.Merge(item.EmailSubject??string.Empty,item),EmailBody=CampaignTracking.ForInternalPreview(mergedBody) });}if(await r.NextResultAsync(token)&&await r.ReadAsync(token)){followUp=r.GetInt64(0);noResponse=r.GetInt64(1);engaged=r.GetInt64(2);replies=r.GetInt64(3);availableTotal=r.GetInt64(4);}if(await r.NextResultAsync(token))while(await r.ReadAsync(token))customFieldColumns.Add(r.GetString(0));return(items,total,availableTotal,followUp,noResponse,engaged,replies,customFieldColumns);}
    }

    private static void AddCampaignAudienceParameters(
        SqlCommand command,
        TenantContext tenant,
        CampaignAudienceFilters filters)
    {
        Add(command, "@companyId", tenant.CompanyId);
        Add(command, "@ownerUserId", filters.OwnerUserId);
        Add(command, "@status", filters.Status);
        Add(command, "@type", filters.Type);
        Add(command, "@types", filters.Types is { Count: > 0 }
            ? JsonSerializer.Serialize(filters.Types)
            : null);
        Add(command, "@prospectIds", filters.ProspectIds is { Count: > 0 }
            ? JsonSerializer.Serialize(filters.ProspectIds)
            : null);
        Add(command, "@field", filters.SearchField ?? "all");
        Add(command, "@search", string.IsNullOrWhiteSpace(filters.Search)
            ? null
            : filters.SearchField == "email" ? filters.Search : $"%{filters.Search}%");
        Add(command, "@createdFrom", filters.CreatedFrom?.ToDateTime(TimeOnly.MinValue));
        Add(command, "@createdTo", filters.CreatedTo?.ToDateTime(TimeOnly.MinValue));
        Add(command, "@updatedFrom", filters.UpdatedFrom?.ToDateTime(TimeOnly.MinValue));
        Add(command, "@updatedTo", filters.UpdatedTo?.ToDateTime(TimeOnly.MinValue));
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
    private static ProspectResponse Read(SqlDataReader r)=>new(r.GetInt64(0),r.GetString(1),r.GetString(2),r.GetString(3),r.IsDBNull(4)?null:r.GetString(4),r.IsDBNull(5)?null:r.GetString(5),r.IsDBNull(6)?null:r.GetString(6),r.IsDBNull(7)?null:r.GetString(7),r.IsDBNull(8)?null:r.GetString(8),r.GetString(9),r.GetFieldValue<DateTimeOffset>(10),r.GetFieldValue<DateTimeOffset>(11),r.IsDBNull(12)?null:r.GetString(12),r.IsDBNull(13)?null:r.GetString(13),r.IsDBNull(14)?null:r.GetGuid(14),r.IsDBNull(15)?null:r.GetDouble(15),r.IsDBNull(16)?null:r.GetDouble(16),r.IsDBNull(17)?null:DeserializeCustomFields(r.GetString(17)));
    private static IReadOnlyDictionary<string,string> DeserializeCustomFields(string json)
    {
        try{return JsonSerializer.Deserialize<Dictionary<string,string>>(json)??new Dictionary<string,string>();}
        catch(JsonException){return new Dictionary<string,string>();}
    }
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
