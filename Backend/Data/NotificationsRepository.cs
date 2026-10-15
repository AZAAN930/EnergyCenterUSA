using Backend.Contracts;
using Backend.Security;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class NotificationsRepository(
    SqlConnectionFactory factory,
    ITenantContextAccessor tenantAccessor)
{
    public async Task<NotificationsPageResponse> GetPageAsync(
        int pageSize,
        long? beforeId,
        CancellationToken token)
    {
        const string sql = """
            SELECT TOP (@pageSize) notification.id,notification.kind,notification.title,
                   notification.message,notification.prospect_id,notification.campaign_id,
                   notification.created_at,CAST(CASE WHEN recipient.read_at IS NULL THEN 0 ELSE 1 END AS bit)
            FROM lead_management.notification_recipients recipient
            JOIN lead_management.notifications notification
              ON notification.company_id=recipient.company_id AND notification.id=recipient.notification_id
            WHERE recipient.company_id=@companyId AND recipient.user_id=@userId
              AND recipient.dismissed_at IS NULL
              AND (@beforeId IS NULL OR notification.id<@beforeId)
            ORDER BY notification.id DESC;

            SELECT COUNT_BIG(*)
            FROM lead_management.notification_recipients
            WHERE company_id=@companyId AND user_id=@userId
              AND dismissed_at IS NULL AND read_at IS NULL;
            """;
        var tenant=tenantAccessor.RequireCurrent();
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",tenant.CompanyId);
        command.Parameters.AddWithValue("@userId",tenant.UserId);
        command.Parameters.AddWithValue("@pageSize",pageSize);
        command.Parameters.AddWithValue("@beforeId",(object?)beforeId??DBNull.Value);
        var items=new List<NotificationResponse>(pageSize);
        await using var reader=await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token))items.Add(Read(reader));
        await reader.NextResultAsync(token);
        var unread=await reader.ReadAsync(token)?reader.GetInt64(0):0;
        long? next=items.Count==pageSize?items[^1].Id:null;
        return new(items,unread,next);
    }

    public Task MarkReadAsync(long id,CancellationToken token)=>UpdateStateAsync("""
        UPDATE lead_management.notification_recipients
        SET read_at=COALESCE(read_at,SYSUTCDATETIME())
        WHERE company_id=@companyId AND user_id=@userId AND notification_id=@id AND dismissed_at IS NULL;
        """,id,token);

    public Task MarkAllReadAsync(CancellationToken token)=>UpdateStateAsync("""
        UPDATE lead_management.notification_recipients
        SET read_at=SYSUTCDATETIME()
        WHERE company_id=@companyId AND user_id=@userId AND read_at IS NULL AND dismissed_at IS NULL;
        """,null,token);

    public Task DismissAllAsync(CancellationToken token)=>UpdateStateAsync("""
        UPDATE lead_management.notification_recipients
        SET read_at=COALESCE(read_at,SYSUTCDATETIME()),dismissed_at=SYSUTCDATETIME()
        WHERE company_id=@companyId AND user_id=@userId AND dismissed_at IS NULL;
        """,null,token);

    public async Task<NotificationResponse> CreateProspectCreatedAsync(
        long sourceEventId,
        Guid companyId,
        Guid ownerUserId,
        ProspectResponse prospect,
        CancellationToken token)
    {
        const string sql="""
            SET XACT_ABORT ON;
            BEGIN TRANSACTION;
            DECLARE @notificationId bigint;
            SELECT @notificationId=id FROM lead_management.notifications WITH(UPDLOCK,HOLDLOCK)
            WHERE company_id=@companyId AND dedupe_key=@dedupeKey;
            IF @notificationId IS NULL
            BEGIN
                INSERT lead_management.notifications(company_id,dedupe_key,kind,title,message,prospect_id)
                VALUES(@companyId,@dedupeKey,'prospect_created',N'New prospect',@message,@prospectId);
                SET @notificationId=SCOPE_IDENTITY();
            END;

            ;WITH recipients AS
            (
                SELECT membership.user_id
                FROM auth.company_memberships membership
                JOIN auth.users app_user ON app_user.id=membership.user_id AND app_user.is_active=1
                WHERE membership.company_id=@companyId AND membership.status='active'
                  AND (membership.user_id=@ownerUserId OR membership.role IN('company_admin','manager'))
                  AND EXISTS(SELECT 1 FROM auth.role_permissions permission
                      WHERE permission.role=membership.role AND permission.permission_code='prospects.read')
                UNION
                SELECT app_user.id
                FROM auth.users app_user
                JOIN auth.user_roles user_role ON user_role.user_id=app_user.id
                JOIN auth.roles role ON role.id=user_role.role_id AND role.code='super_admin'
                WHERE app_user.is_active=1
            )
            INSERT lead_management.notification_recipients(company_id,notification_id,user_id)
            SELECT @companyId,@notificationId,recipient.user_id FROM recipients recipient
            WHERE NOT EXISTS(SELECT 1 FROM lead_management.notification_recipients existing
                WHERE existing.notification_id=@notificationId AND existing.user_id=recipient.user_id);

            SELECT id,kind,title,message,prospect_id,campaign_id,created_at,CAST(0 AS bit)
            FROM lead_management.notifications WHERE company_id=@companyId AND id=@notificationId;
            COMMIT TRANSACTION;
            """;
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",companyId);
        command.Parameters.AddWithValue("@ownerUserId",ownerUserId);
        command.Parameters.AddWithValue("@prospectId",prospect.Id);
        command.Parameters.AddWithValue("@dedupeKey",$"realtime:{sourceEventId}");
        command.Parameters.AddWithValue("@message",$"New prospect created: {prospect.DisplayId} — {prospect.Name}");
        await using var reader=await command.ExecuteReaderAsync(token);
        if(!await reader.ReadAsync(token))
            throw new InvalidOperationException("SQL Server did not return the persisted notification.");
        return Read(reader);
    }

    public async Task<NotificationResponse?> GetCampaignEmailOpenedAsync(
        Guid companyId,long prospectId,CancellationToken token)
    {
        const string sql="""
            SELECT id,kind,title,message,prospect_id,campaign_id,created_at,CAST(0 AS bit)
            FROM lead_management.notifications
            WHERE company_id=@companyId
              AND dedupe_key='campaign-email-opened:'+CONVERT(varchar(20),@prospectId);
            """;
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",companyId);
        command.Parameters.AddWithValue("@prospectId",prospectId);
        await using var reader=await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token)?Read(reader):null;
    }

    private async Task UpdateStateAsync(string sql,long? id,CancellationToken token)
    {
        var tenant=tenantAccessor.RequireCurrent();
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",tenant.CompanyId);
        command.Parameters.AddWithValue("@userId",tenant.UserId);
        if(id.HasValue)command.Parameters.AddWithValue("@id",id.Value);
        await command.ExecuteNonQueryAsync(token);
    }

    private static NotificationResponse Read(SqlDataReader reader)=>new(
        reader.GetInt64(0),reader.GetString(1),reader.GetString(2),reader.GetString(3),
        reader.IsDBNull(4)?null:reader.GetInt64(4),reader.IsDBNull(5)?null:reader.GetInt64(5),
        reader.GetFieldValue<DateTimeOffset>(6),reader.GetBoolean(7));
}
