using Backend.Contracts;
using Npgsql;
using NpgsqlTypes;

namespace Backend.Data;

public sealed class LiveFeedRepository(NpgsqlDataSource dataSource)
{
    public async Task<(IReadOnlyList<LiveFeedResponse> Items, long TotalCount)> GetPageAsync(
        int page,
        int pageSize,
        string? status,
        string? type,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, display_id, name, type, phone, email, address, zipcode,
                   status, opened_at, created_at, email_subject, email_body,
                   updated_at, total_count
            FROM lead_management.get_live_feed(@page, @page_size, @status, @type);
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("page", page);
        command.Parameters.AddWithValue("page_size", pageSize);
        command.Parameters.AddWithValue("status", NpgsqlDbType.Varchar, (object?)status ?? DBNull.Value);
        command.Parameters.AddWithValue("type", NpgsqlDbType.Varchar, (object?)type ?? DBNull.Value);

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
