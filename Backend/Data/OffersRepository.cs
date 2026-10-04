using Backend.Contracts;
using Microsoft.Data.SqlClient;
using Backend.Security;

namespace Backend.Data;

public sealed class OffersRepository(SqlConnectionFactory factory, ITenantContextAccessor tenantAccessor)
{
    private const string Columns = "id,name,email_subject,email_body,is_active,approval_status,created_by,created_at,updated_at,reviewed_by,reviewed_at,review_reason";

    public async Task<IReadOnlyList<OfferResponse>> GetAllAsync(CancellationToken token)
    {
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand($"SELECT {Columns} FROM lead_management.offers WHERE company_id=@companyId ORDER BY created_at DESC,id DESC", connection);
        AddTenant(command);
        await using var reader = await command.ExecuteReaderAsync(token);
        var offers = new List<OfferResponse>();
        while (await reader.ReadAsync(token)) offers.Add(Read(reader));
        return offers;
    }

    public async Task<OfferResponse?> GetCurrentAsync(CancellationToken token)
    {
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand($"SELECT TOP (1) {Columns} FROM lead_management.offers WHERE company_id=@companyId AND is_active=1 AND approval_status='Approved' ORDER BY updated_at DESC,id DESC", connection);
        AddTenant(command);
        await using var reader = await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token) ? Read(reader) : null;
    }

    public async Task<OfferResponse> CreateAsync(CreateOfferRequest request, string actor, CancellationToken token)
    {
        const string sql = """
            UPDATE lead_management.offers SET is_active=0,updated_at=SYSUTCDATETIME()
            WHERE company_id=@companyId AND is_active=1;
            INSERT INTO lead_management.offers(company_id,name,email_subject,email_body,is_active,approval_status,created_by)
            OUTPUT inserted.id,inserted.name,inserted.email_subject,inserted.email_body,inserted.is_active,inserted.approval_status,inserted.created_by,inserted.created_at,inserted.updated_at,inserted.reviewed_by,inserted.reviewed_at,inserted.review_reason
            VALUES(@companyId,@name,@subject,@body,1,'Approved',@actor);
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(token);
        await using var command = new SqlCommand(sql, connection, transaction);
        AddTenant(command);
        Add(command, "@name", request.Name.Trim());
        Add(command, "@subject", request.EmailSubject.Trim());
        Add(command, "@body", request.EmailBody);
        Add(command, "@actor", actor);
        OfferResponse offer;
        await using (var reader = await command.ExecuteReaderAsync(token))
        {
            if (!await reader.ReadAsync(token)) throw new InvalidOperationException("SQL Server did not return the created offer.");
            offer = Read(reader);
        }
        await transaction.CommitAsync(token);
        return offer;
    }

    public async Task<OfferResponse?> SetActiveAsync(long id, bool isActive, CancellationToken token)
    {
        const string sql = """
            UPDATE lead_management.offers SET is_active=0,updated_at=SYSUTCDATETIME()
            WHERE company_id=@companyId AND @active=1 AND id<>@id AND is_active=1;
            UPDATE lead_management.offers SET is_active=@active,updated_at=SYSUTCDATETIME()
            OUTPUT inserted.id,inserted.name,inserted.email_subject,inserted.email_body,inserted.is_active,inserted.approval_status,inserted.created_by,inserted.created_at,inserted.updated_at,inserted.reviewed_by,inserted.reviewed_at,inserted.review_reason
            WHERE company_id=@companyId AND id=@id AND (@active=0 OR approval_status='Approved');
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(token);
        await using var command = new SqlCommand(sql, connection, transaction);
        AddTenant(command);
        Add(command, "@id", id);
        Add(command, "@active", isActive);
        OfferResponse? offer;
        await using (var reader = await command.ExecuteReaderAsync(token))
            offer = await reader.ReadAsync(token) ? Read(reader) : null;
        if (offer is null) await transaction.RollbackAsync(token);
        else await transaction.CommitAsync(token);
        return offer;
    }

    public async Task<OfferResponse?> UpdateAsync(long id, UpdateOfferRequest request, CancellationToken token)
    {
        const string sql = """
            UPDATE lead_management.offers
            SET name=@name,email_subject=@subject,email_body=@body,approval_status='Approved',reviewed_by=NULL,reviewed_at=NULL,review_reason=NULL,updated_at=SYSUTCDATETIME()
            OUTPUT inserted.id,inserted.name,inserted.email_subject,inserted.email_body,inserted.is_active,inserted.approval_status,inserted.created_by,inserted.created_at,inserted.updated_at,inserted.reviewed_by,inserted.reviewed_at,inserted.review_reason
            WHERE company_id=@companyId AND id=@id;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        AddTenant(command);
        Add(command, "@id", id);
        Add(command, "@name", request.Name.Trim());
        Add(command, "@subject", request.EmailSubject.Trim());
        Add(command, "@body", request.EmailBody);
        await using var reader = await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token) ? Read(reader) : null;
    }

    public async Task<bool> DeleteAsync(long id, CancellationToken token)
    {
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand("DELETE FROM lead_management.offers WHERE company_id=@companyId AND id=@id", connection);
        AddTenant(command);
        Add(command, "@id", id);
        return await command.ExecuteNonQueryAsync(token) == 1;
    }

    public async Task<IReadOnlyList<OfferResponse>> GetPendingAsync(CancellationToken token)
    {
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand($"SELECT {Columns} FROM lead_management.offers WHERE company_id=@companyId AND approval_status='Pending' ORDER BY created_at,id", connection);
        AddTenant(command);
        await using var reader = await command.ExecuteReaderAsync(token);
        var offers = new List<OfferResponse>();
        while (await reader.ReadAsync(token)) offers.Add(Read(reader));
        return offers;
    }

    public async Task<OfferResponse?> ReviewAsync(long id, bool approved, string reason, string reviewer, CancellationToken token)
    {
        const string sql = """
            UPDATE lead_management.offers
            SET approval_status=@status,is_active=0,reviewed_by=@reviewer,reviewed_at=SYSUTCDATETIME(),review_reason=@reason,updated_at=SYSUTCDATETIME()
            OUTPUT inserted.id,inserted.name,inserted.email_subject,inserted.email_body,inserted.is_active,inserted.approval_status,inserted.created_by,inserted.created_at,inserted.updated_at,inserted.reviewed_by,inserted.reviewed_at,inserted.review_reason
            WHERE company_id=@companyId AND id=@id AND approval_status='Pending';
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command = new SqlCommand(sql, connection);
        AddTenant(command);
        Add(command, "@id", id);
        Add(command, "@status", approved ? "Approved" : "Rejected");
        Add(command, "@reviewer", reviewer);
        Add(command, "@reason", reason.Trim());
        await using var reader = await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token) ? Read(reader) : null;
    }

    private static void Add(SqlCommand command, string name, object value) => command.Parameters.AddWithValue(name, value);
    private void AddTenant(SqlCommand command) => Add(command, "@companyId", tenantAccessor.RequireCurrent().CompanyId);
    private static OfferResponse Read(SqlDataReader reader) => new(
        reader.GetInt64(0), reader.GetString(1), reader.GetString(2), reader.GetString(3),
        reader.GetBoolean(4), reader.GetString(5), reader.GetString(6),
        reader.GetFieldValue<DateTimeOffset>(7), reader.GetFieldValue<DateTimeOffset>(8),
        reader.IsDBNull(9) ? null : reader.GetString(9),
        reader.IsDBNull(10) ? null : reader.GetFieldValue<DateTimeOffset>(10),
        reader.IsDBNull(11) ? null : reader.GetString(11));
}
