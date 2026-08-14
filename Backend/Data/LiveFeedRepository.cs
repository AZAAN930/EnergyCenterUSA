using Backend.Contracts;
using Npgsql;

namespace Backend.Data;

public sealed class LiveFeedRepository(NpgsqlDataSource dataSource)
{
    public async Task<LiveFeedResponse?> RecordEmailOpenedAsync(
        long prospectId,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, display_id, name, type, phone, email, address, zipcode,
                   status, opened_at, created_at, email_subject, email_body, updated_at
            FROM lead_management.record_email_opened(@prospect_id);
            """;

        await using var command = dataSource.CreateCommand(sql);
        command.Parameters.AddWithValue("prospect_id", prospectId);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken)) return null;

        return new LiveFeedResponse(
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
}
