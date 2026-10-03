using System.Data;
using Microsoft.Data.SqlClient;
using Backend.Security;

namespace Backend.Data;

public sealed class LeadChatOwnershipRepository(SqlConnectionFactory factory, ITenantContextAccessor tenantAccessor)
{
    private const string ConversationResourceType = "conversation";
    private const string JobResourceType = "job";

    public Task<bool> RecordConversationOwnerAsync(
        Guid conversationId,
        Guid userId,
        CancellationToken cancellationToken) =>
        RecordOwnerAsync(ConversationResourceType, conversationId, userId, cancellationToken);

    public Task<bool> RecordJobOwnerAsync(
        Guid jobId,
        Guid userId,
        CancellationToken cancellationToken) =>
        RecordOwnerAsync(JobResourceType, jobId, userId, cancellationToken);

    public Task<bool> IsConversationOwnerAsync(
        Guid conversationId,
        Guid userId,
        CancellationToken cancellationToken) =>
        IsOwnerAsync(ConversationResourceType, conversationId, userId, cancellationToken);

    public Task<bool> IsJobOwnerAsync(
        Guid jobId,
        Guid userId,
        CancellationToken cancellationToken) =>
        IsOwnerAsync(JobResourceType, jobId, userId, cancellationToken);

    public async Task<Guid?> GetJobOwnerAsync(
        Guid jobId,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT owner_user_id
            FROM app_config.lead_chat_resource_owners
            WHERE company_id=@company_id AND resource_type = @resource_type AND resource_id = @resource_id;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddResourceParameters(command, JobResourceType, jobId);
        return await command.ExecuteScalarAsync(cancellationToken) is Guid ownerUserId
            ? ownerUserId
            : null;
    }

    private async Task<bool> RecordOwnerAsync(
        string resourceType,
        Guid resourceId,
        Guid userId,
        CancellationToken cancellationToken)
    {
        const string selectSql = """
            SELECT owner_user_id
            FROM app_config.lead_chat_resource_owners WITH (UPDLOCK, HOLDLOCK)
            WHERE company_id=@company_id AND resource_type = @resource_type AND resource_id = @resource_id;
            """;
        const string insertSql = """
            INSERT INTO app_config.lead_chat_resource_owners(company_id,resource_type, resource_id, owner_user_id)
            VALUES(@company_id,@resource_type, @resource_id, @owner_user_id);
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var transaction = (SqlTransaction)await connection.BeginTransactionAsync(
            IsolationLevel.Serializable,
            cancellationToken);
        await using var select = new SqlCommand(selectSql, connection, transaction);
        AddResourceParameters(select, resourceType, resourceId);
        var existingOwner = await select.ExecuteScalarAsync(cancellationToken);
        if (existingOwner is Guid ownerUserId)
        {
            await transaction.CommitAsync(cancellationToken);
            return ownerUserId == userId;
        }

        await using var insert = new SqlCommand(insertSql, connection, transaction);
        AddResourceParameters(insert, resourceType, resourceId);
        insert.Parameters.AddWithValue("@owner_user_id", userId);
        await insert.ExecuteNonQueryAsync(cancellationToken);
        await transaction.CommitAsync(cancellationToken);
        return true;
    }

    private async Task<bool> IsOwnerAsync(
        string resourceType,
        Guid resourceId,
        Guid userId,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT CASE WHEN EXISTS (
                SELECT 1
                FROM app_config.lead_chat_resource_owners
                WHERE company_id=@company_id AND resource_type = @resource_type
                  AND resource_id = @resource_id
                  AND owner_user_id = @owner_user_id
            ) THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END;
            """;

        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddResourceParameters(command, resourceType, resourceId);
        command.Parameters.AddWithValue("@owner_user_id", userId);
        return (bool)(await command.ExecuteScalarAsync(cancellationToken) ?? false);
    }

    private void AddResourceParameters(
        SqlCommand command,
        string resourceType,
        Guid resourceId)
    {
        command.Parameters.AddWithValue("@company_id",tenantAccessor.RequireCurrent().CompanyId);
        command.Parameters.AddWithValue("@resource_type", resourceType);
        command.Parameters.AddWithValue("@resource_id", resourceId);
    }
}
