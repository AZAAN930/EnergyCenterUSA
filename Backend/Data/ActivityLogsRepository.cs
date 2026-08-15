using System.Text.Json;
using Backend.Contracts;
using Npgsql;
using NpgsqlTypes;

namespace Backend.Data;

public sealed class ActivityLogsRepository(NpgsqlDataSource dataSource)
{
    public async Task<(IReadOnlyList<ActivityLogResponse> Items, long TotalCount)> GetPageAsync(
        int page,
        int pageSize,
        string? source,
        string? eventType,
        string? search,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, event_type, source, prospect_id, prospect_display_id,
                   prospect_name, old_status, new_status, message, actor, created_at,
                   count(*) OVER () AS total_count
            FROM lead_management.activity_logs
            WHERE (@source IS NULL OR source = @source)
              AND (@event_type IS NULL OR event_type = @event_type)
              AND (
                  @search IS NULL
                  OR prospect_display_id ILIKE '%' || @search || '%'
                  OR prospect_name ILIKE '%' || @search || '%'
                  OR message ILIKE '%' || @search || '%'
                  OR actor ILIKE '%' || @search || '%'
              )
            ORDER BY created_at DESC, id DESC
            LIMIT @page_size
            OFFSET ((@page - 1) * @page_size);
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("page", page);
        command.Parameters.AddWithValue("page_size", pageSize);
        command.Parameters.AddWithValue("source", NpgsqlDbType.Varchar, (object?)source ?? DBNull.Value);
        command.Parameters.AddWithValue("event_type", NpgsqlDbType.Varchar, (object?)eventType ?? DBNull.Value);
        command.Parameters.AddWithValue("search", NpgsqlDbType.Text, (object?)search ?? DBNull.Value);

        var items = new List<ActivityLogResponse>(pageSize);
        long totalCount = 0;
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        while (await reader.ReadAsync(cancellationToken))
        {
            totalCount = reader.GetInt64(11);
            items.Add(ReadActivityLog(reader));
        }

        return (items, totalCount);
    }

    public async Task<ActivityLogResponse> RecordScraperRunAsync(
        ScraperRunActivityRequest request,
        string actor,
        CancellationToken cancellationToken)
    {
        var state = request.State.Trim().ToLowerInvariant();
        var mode = request.Mode.Trim().ToLowerInvariant();
        var eventType = $"scraper_run_{state}";
        var target = mode switch
        {
            "single_zip" => $"ZIP {request.ZipCode}",
            "bulk_import" => $"{request.ZipCount} ZIP codes" +
                (string.IsNullOrWhiteSpace(request.FileName) ? string.Empty : $" from {request.FileName}"),
            "scheduled" => request.Schedule ?? "the configured schedule",
            _ => mode
        };
        var message = state switch
        {
            "started" => $"{ScraperModeLabel(mode)} scraper run started for {target}.",
            "completed" => $"{ScraperModeLabel(mode)} scraper run completed for {target}.",
            "failed" => $"{ScraperModeLabel(mode)} scraper run failed for {target}: " +
                (string.IsNullOrWhiteSpace(request.ErrorMessage) ? "Unknown error." : request.ErrorMessage.Trim()),
            _ => throw new ArgumentOutOfRangeException(nameof(request.State))
        };
        var metadata = JsonSerializer.Serialize(new
        {
            mode,
            state,
            request.ZipCount,
            request.ZipCode,
            request.ZipCodes,
            request.BusinessType,
            request.FileName,
            request.Schedule,
            request.ErrorMessage
        });

        const string sql = """
            INSERT INTO lead_management.activity_logs (
                event_type, source, new_status, message, actor, metadata)
            VALUES (@event_type, 'Scraper', @state, @message, @actor, @metadata)
            RETURNING id, event_type, source, prospect_id, prospect_display_id,
                      prospect_name, old_status, new_status, message, actor, created_at;
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("event_type", NpgsqlDbType.Varchar, eventType);
        command.Parameters.AddWithValue("state", NpgsqlDbType.Varchar, state);
        command.Parameters.AddWithValue("message", NpgsqlDbType.Text, message);
        command.Parameters.AddWithValue("actor", NpgsqlDbType.Varchar, actor);
        command.Parameters.AddWithValue("metadata", NpgsqlDbType.Jsonb, metadata);

        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
            throw new InvalidOperationException("PostgreSQL did not return the created activity log.");
        return ReadActivityLog(reader);
    }

    private static string ScraperModeLabel(string mode) => mode switch
    {
        "single_zip" => "Single ZIP",
        "bulk_import" => "Bulk import",
        "scheduled" => "Scheduled",
        _ => "Scraper"
    };

    private static ActivityLogResponse ReadActivityLog(NpgsqlDataReader reader) => new(
        reader.GetInt64(0),
        reader.GetString(1),
        reader.GetString(2),
        reader.IsDBNull(3) ? null : reader.GetInt64(3),
        reader.IsDBNull(4) ? null : reader.GetString(4),
        reader.IsDBNull(5) ? null : reader.GetString(5),
        reader.IsDBNull(6) ? null : reader.GetString(6),
        reader.IsDBNull(7) ? null : reader.GetString(7),
        reader.GetString(8),
        reader.GetString(9),
        reader.GetFieldValue<DateTimeOffset>(10));
}
