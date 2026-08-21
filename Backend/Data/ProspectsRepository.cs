using Backend.Contracts;
using Npgsql;
using NpgsqlTypes;

namespace Backend.Data;

public sealed class ProspectsRepository(
    NpgsqlDataSource dataSource,
    ILogger<ProspectsRepository> logger)
{
    public async Task<ProspectResponse> CreateAsync(
        CreateProspectRequest request,
        string actor,
        CancellationToken cancellationToken)
    {
        const string sql = """
            WITH actor_context AS MATERIALIZED (
                SELECT set_config('app.actor', @actor, true)
            )
            SELECT created.id, created.display_id, created.name, created.type,
                   created.phone, created.email, created.address, created.zipcode,
                   created.status, created.created_at, created.updated_at,
                   NULL::text AS email_subject, NULL::text AS email_body
            FROM actor_context
            CROSS JOIN LATERAL lead_management.create_prospect(
                @name, @type, @phone, @email, @address, @zipcode, @status) AS created;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("name", NpgsqlDbType.Varchar, request.Name);
        command.Parameters.AddWithValue("type", NpgsqlDbType.Varchar, request.Type);
        command.Parameters.AddWithValue("phone", NpgsqlDbType.Varchar, (object?)request.Phone ?? DBNull.Value);
        command.Parameters.AddWithValue("email", NpgsqlDbType.Varchar, (object?)request.Email ?? DBNull.Value);
        command.Parameters.AddWithValue("address", NpgsqlDbType.Text, (object?)request.Address ?? DBNull.Value);
        command.Parameters.AddWithValue("zipcode", NpgsqlDbType.Varchar, (object?)request.Zipcode ?? DBNull.Value);
        command.Parameters.AddWithValue("status", NpgsqlDbType.Varchar, request.Status ?? "Queued");
        command.Parameters.AddWithValue("actor", NpgsqlDbType.Text, actor);

        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
            throw new InvalidOperationException("PostgreSQL did not return the created prospect.");
        return ReadProspect(reader);
    }

    public async Task<ProspectResponse?> UpdateStatusAsync(
        long id,
        string status,
        string actor,
        CancellationToken cancellationToken)
    {
        const string sql = """
            WITH actor_context AS MATERIALIZED (
                SELECT set_config('app.actor', @actor, true)
            ), updated AS (
                SELECT *
                FROM actor_context
                CROSS JOIN LATERAL lead_management.update_prospect_status(@id, @status)
            )
            SELECT u.id, u.display_id, u.name, u.type, u.phone, u.email, u.address,
                   u.zipcode, u.status, u.created_at, u.updated_at,
                   p.email_subject, p.email_body
            FROM updated AS u
            JOIN lead_management.prospects AS p ON p.id = u.id;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("id", id);
        command.Parameters.AddWithValue("status", NpgsqlDbType.Varchar, status);
        command.Parameters.AddWithValue("actor", NpgsqlDbType.Text, actor);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken)) return null;

        return ReadProspect(reader);
    }

    public async Task<ProspectEmailContentResponse?> UpdateEmailContentAsync(
        long id,
        string emailSubject,
        string emailBody,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, display_id, email_subject, email_body, updated_at
            FROM lead_management.update_prospect_email_content(
                @id, @email_subject, @email_body);
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("id", id);
        command.Parameters.AddWithValue("email_subject", NpgsqlDbType.Text, emailSubject);
        command.Parameters.AddWithValue("email_body", NpgsqlDbType.Text, emailBody);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken)) return null;

        return new ProspectEmailContentResponse(
            reader.GetInt64(0),
            reader.GetString(1),
            reader.GetString(2),
            reader.GetString(3),
            reader.GetFieldValue<DateTimeOffset>(4));
    }

    public async Task<ProspectResponse?> GetByIdAsync(
        long id,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, display_id, name, type, phone, email, address, zipcode,
                   status, created_at, updated_at, email_subject, email_body
            FROM lead_management.prospects
            WHERE id = @id;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("id", id);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        return await reader.ReadAsync(cancellationToken) ? ReadProspect(reader) : null;
    }

    public async Task<(IReadOnlyList<ProspectResponse> Items, long TotalCount)> GetPageAsync(
        int page,
        int pageSize,
        string? status,
        string? type,
        string searchField,
        string? search,
        DateOnly? createdFrom,
        DateOnly? createdTo,
        DateOnly? updatedFrom,
        DateOnly? updatedTo,
        CancellationToken cancellationToken)
    {
        try
        {
            return await GetPageOnceAsync(
                page, pageSize, status, type,
                searchField, search,
                createdFrom, createdTo, updatedFrom, updatedTo,
                cancellationToken);
        }
        catch (NpgsqlException exception) when (
            !cancellationToken.IsCancellationRequested && IsTransientConnectionFailure(exception))
        {
            logger.LogWarning(exception, "The PostgreSQL connection was interrupted; retrying the prospects query once.");
            await Task.Delay(TimeSpan.FromMilliseconds(150), cancellationToken);
            return await GetPageOnceAsync(
                page, pageSize, status, type,
                searchField, search,
                createdFrom, createdTo, updatedFrom, updatedTo,
                cancellationToken);
        }
    }

    private async Task<(IReadOnlyList<ProspectResponse> Items, long TotalCount)> GetPageOnceAsync(
        int page,
        int pageSize,
        string? status,
        string? type,
        string searchField,
        string? search,
        DateOnly? createdFrom,
        DateOnly? createdTo,
        DateOnly? updatedFrom,
        DateOnly? updatedTo,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, display_id, name, type, phone, email, address, zipcode,
                   status, created_at, updated_at, email_subject, email_body,
                   count(*) OVER () AS total_count
            FROM lead_management.prospects
            WHERE (@status IS NULL OR status = @status)
              AND (@type IS NULL OR type = @type)
              AND (
                  @search IS NULL
                  OR (@search_field = 'id' AND (display_id ILIKE @search OR id::text ILIKE @search))
                  OR (@search_field = 'name' AND name ILIKE @search)
                  OR (@search_field = 'zipcode' AND zipcode ILIKE @search)
              )
              AND (@created_from IS NULL OR created_at >= @created_from::date)
              AND (@created_to IS NULL OR created_at < (@created_to::date + 1))
              AND (@updated_from IS NULL OR updated_at >= @updated_from::date)
              AND (@updated_to IS NULL OR updated_at < (@updated_to::date + 1))
            ORDER BY created_at DESC, id DESC
            LIMIT @page_size
            OFFSET ((@page - 1) * @page_size);
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("page", page);
        command.Parameters.AddWithValue("page_size", pageSize);
        command.Parameters.AddWithValue("status", NpgsqlDbType.Varchar, (object?)status ?? DBNull.Value);
        command.Parameters.AddWithValue("type", NpgsqlDbType.Varchar, (object?)type ?? DBNull.Value);
        command.Parameters.AddWithValue("search_field", NpgsqlDbType.Varchar, searchField);
        command.Parameters.AddWithValue(
            "search",
            NpgsqlDbType.Text,
            string.IsNullOrWhiteSpace(search) ? DBNull.Value : $"%{search}%");
        command.Parameters.AddWithValue("created_from", NpgsqlDbType.Date, (object?)createdFrom ?? DBNull.Value);
        command.Parameters.AddWithValue("created_to", NpgsqlDbType.Date, (object?)createdTo ?? DBNull.Value);
        command.Parameters.AddWithValue("updated_from", NpgsqlDbType.Date, (object?)updatedFrom ?? DBNull.Value);
        command.Parameters.AddWithValue("updated_to", NpgsqlDbType.Date, (object?)updatedTo ?? DBNull.Value);

        var items = new List<ProspectResponse>(pageSize);
        long totalCount = 0;
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        while (await reader.ReadAsync(cancellationToken))
        {
            totalCount = reader.GetInt64(13);
            items.Add(ReadProspect(reader));
        }

        return (items, totalCount);
    }

    private static bool IsTransientConnectionFailure(NpgsqlException exception) =>
        exception.IsTransient || exception.InnerException is IOException;

    private static ProspectResponse ReadProspect(NpgsqlDataReader reader) => new(
        reader.GetInt64(0),
        reader.GetString(1),
        reader.GetString(2),
        reader.GetString(3),
        reader.IsDBNull(4) ? null : reader.GetString(4),
        reader.IsDBNull(5) ? null : reader.GetString(5),
        reader.IsDBNull(6) ? null : reader.GetString(6),
        reader.IsDBNull(7) ? null : reader.GetString(7),
            reader.GetString(8),
            reader.GetFieldValue<DateTimeOffset>(9),
            reader.GetFieldValue<DateTimeOffset>(10),
            reader.IsDBNull(11) ? null : reader.GetString(11),
            reader.IsDBNull(12) ? null : reader.GetString(12));
}
