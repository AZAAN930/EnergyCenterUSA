using Backend.Contracts;
using Npgsql;
using NpgsqlTypes;

namespace Backend.Data;

public sealed class LiveFeedRepository(NpgsqlDataSource dataSource)
{
    public async Task<LiveFeedResponse?> GetByIdAsync(
        long id,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, display_id, name, type, phone, email, address, zipcode,
                   status, opened_at, created_at, email_subject, email_body, updated_at
            FROM lead_management.live_feed
            WHERE id = @id;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("id", id);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        return await reader.ReadAsync(cancellationToken) ? ReadLiveFeed(reader) : null;
    }

    public async Task<(IReadOnlyList<LiveFeedResponse> Items, long TotalCount)> GetPageAsync(
        int page,
        int pageSize,
        string? status,
        string? type,
        string searchField,
        string? search,
        DateOnly? openedFrom,
        DateOnly? openedTo,
        DateOnly? createdFrom,
        DateOnly? createdTo,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, display_id, name, type, phone, email, address, zipcode,
                   status, opened_at, created_at, email_subject, email_body,
                   updated_at, count(*) OVER () AS total_count
            FROM lead_management.live_feed
            WHERE (@status IS NULL OR status = @status)
              AND (@type IS NULL OR type = @type)
              AND (
                  @search IS NULL
                  OR (@search_field = 'id' AND (display_id ILIKE @search OR id::text ILIKE @search))
                  OR (@search_field = 'name' AND name ILIKE @search)
                  OR (@search_field = 'zipcode' AND zipcode ILIKE @search)
              )
              AND (@opened_from IS NULL OR opened_at >= @opened_from::date)
              AND (@opened_to IS NULL OR opened_at < (@opened_to::date + 1))
              AND (@created_from IS NULL OR created_at >= @created_from::date)
              AND (@created_to IS NULL OR created_at < (@created_to::date + 1))
            ORDER BY opened_at DESC NULLS LAST, id DESC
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
        command.Parameters.AddWithValue("opened_from", NpgsqlDbType.Date, (object?)openedFrom ?? DBNull.Value);
        command.Parameters.AddWithValue("opened_to", NpgsqlDbType.Date, (object?)openedTo ?? DBNull.Value);
        command.Parameters.AddWithValue("created_from", NpgsqlDbType.Date, (object?)createdFrom ?? DBNull.Value);
        command.Parameters.AddWithValue("created_to", NpgsqlDbType.Date, (object?)createdTo ?? DBNull.Value);

        var items = new List<LiveFeedResponse>(pageSize);
        long totalCount = 0;
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        while (await reader.ReadAsync(cancellationToken))
        {
            totalCount = reader.GetInt64(14);
            items.Add(ReadLiveFeed(reader));
        }

        return (items, totalCount);
    }

    public async Task<LiveFeedResponse?> RecordEmailOpenedAsync(
        long prospectId,
        string actor,
        CancellationToken cancellationToken)
    {
        const string sql = """
            WITH actor_context AS MATERIALIZED (
                SELECT set_config('app.actor', @actor, true)
            )
            SELECT live.id, live.display_id, live.name, live.type, live.phone,
                   live.email, live.address, live.zipcode, live.status, live.opened_at,
                   live.created_at, live.email_subject, live.email_body, live.updated_at
            FROM actor_context
            CROSS JOIN LATERAL lead_management.record_email_opened(@prospect_id) AS live;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("prospect_id", prospectId);
        command.Parameters.AddWithValue("actor", NpgsqlDbType.Text, actor);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken)) return null;

        return ReadLiveFeed(reader);
    }

    private static LiveFeedResponse ReadLiveFeed(NpgsqlDataReader reader) =>
        new(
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
            reader.IsDBNull(12) ? null : reader.GetString(12),
            reader.GetFieldValue<DateTimeOffset>(13));
}
