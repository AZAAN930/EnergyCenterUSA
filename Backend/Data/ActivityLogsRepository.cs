using System.Text.Json;
using Backend.Contracts;
using Microsoft.Data.SqlClient;
using Backend.Security;

namespace Backend.Data;

public sealed class ActivityLogsRepository(SqlConnectionFactory factory, ITenantContextAccessor tenantAccessor)
{
    public async Task<(IReadOnlyList<ActivityLogResponse> Items, long TotalCount)> GetPageAsync(
        int page,
        int pageSize,
        string? source,
        string? eventType,
        string? search,
        Guid? ownerUserId,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id, event_type, source, prospect_id, prospect_display_id,
                   prospect_name, old_status, new_status, message, actor, created_at,
                   COUNT_BIG(*) OVER () AS total_count
            FROM lead_management.activity_logs
            WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId)
              AND (@source IS NULL OR source = @source)
              AND (@event_type IS NULL OR event_type = @event_type)
              AND (
                  @search IS NULL
                  OR prospect_display_id LIKE '%' + @search + '%'
                  OR prospect_name LIKE '%' + @search + '%'
                  OR message LIKE '%' + @search + '%'
                  OR actor LIKE '%' + @search + '%'
              )
            ORDER BY created_at DESC, id DESC
            OFFSET ((@page - 1) * @page_size) ROWS FETCH NEXT @page_size ROWS ONLY;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddTenant(command, ownerUserId);
        command.Parameters.AddWithValue("@page", page);
        command.Parameters.AddWithValue("@page_size", pageSize);
        command.Parameters.AddWithValue("@source", (object?)source ?? DBNull.Value);
        command.Parameters.AddWithValue("@event_type", (object?)eventType ?? DBNull.Value);
        command.Parameters.AddWithValue("@search", (object?)search ?? DBNull.Value);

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
                company_id, owner_user_id, event_type, source, new_status, message, actor, metadata)
            OUTPUT inserted.id, inserted.event_type, inserted.source, inserted.prospect_id,
                   inserted.prospect_display_id, inserted.prospect_name, inserted.old_status,
                   inserted.new_status, inserted.message, inserted.actor, inserted.created_at
            VALUES (@companyId, @actorUserId, @event_type, 'Scraper', @state, @message, @actor, @metadata);
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddTenant(command);
        command.Parameters.AddWithValue("@event_type", eventType);
        command.Parameters.AddWithValue("@state", state);
        command.Parameters.AddWithValue("@message", message);
        command.Parameters.AddWithValue("@actor", actor);
        command.Parameters.AddWithValue("@metadata", metadata);

        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
            throw new InvalidOperationException("SQL Server did not return the created activity log.");
        return ReadActivityLog(reader);
    }

    private void AddTenant(SqlCommand command, Guid? requestedOwnerUserId = null)
    {
        var tenant=tenantAccessor.RequireCurrent();
        command.Parameters.AddWithValue("@companyId",tenant.CompanyId);
        command.Parameters.AddWithValue("@ownerUserId",(object?)tenant.ResolveOwnerUserId(requestedOwnerUserId)??DBNull.Value);
        command.Parameters.AddWithValue("@actorUserId",tenant.UserId);
    }

    private static string ScraperModeLabel(string mode) => mode switch
    {
        "single_zip" => "Single ZIP",
        "bulk_import" => "Bulk import",
        "scheduled" => "Scheduled",
        _ => "Scraper"
    };

    private static ActivityLogResponse ReadActivityLog(SqlDataReader reader) => new(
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
