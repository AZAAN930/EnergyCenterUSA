using System.Data;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Backend.Contracts;
using Backend.Security;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class InboxRepository(SqlConnectionFactory factory, ITenantContextAccessor tenant)
{
    private const string Columns = "m.id,m.company_id,m.mailbox_id,m.folder,m.uid_validity,m.provider_uid,m.content_json,m.received_at,m.is_read,m.delivery_status,m.client_request_id,m.reply_to_id";
    // Inbox events use per-instance observers; keep them out of older workers' destructive event queue.
    private const string PublishChange = """
        INSERT lead_management.realtime_events(event_type,record_id,company_id,owner_user_id,processed_at)
        SELECT TOP(1) 'InboxChanged',message.id,message.company_id,mailbox.created_by,SYSUTCDATETIME()
        FROM @changed changed
        JOIN lead_management.inbox_messages message ON message.id=changed.id AND message.company_id=@companyId
        JOIN app_config.mailpool_mailboxes mailbox ON mailbox.company_id=message.company_id AND mailbox.id=message.mailbox_id;
        """;

    internal static byte[] ThreadKey(InboxEmailContent content) => SHA256.HashData(Encoding.UTF8.GetBytes(
        content.References.FirstOrDefault() ?? content.InReplyTo ?? content.MessageId ?? Guid.NewGuid().ToString()));

    private async Task<SqlConnection> Open(CancellationToken token)
    {
        var connection = factory.CreateConnection();
        try { await connection.OpenAsync(token); return connection; }
        catch { await connection.DisposeAsync(); throw; }
    }

    private static SqlCommand Command(SqlConnection connection, string sql, params (string Name, object? Value)[] values)
    {
        var command = new SqlCommand(sql, connection);
        foreach (var (name, value) in values) command.Parameters.AddWithValue(name, value ?? DBNull.Value);
        return command;
    }

    private static StoredInboxEmail Read(SqlDataReader reader) => new(
        reader.GetInt64(0), reader.GetGuid(1), reader.GetGuid(2), reader.GetString(3),
        reader.IsDBNull(4) ? null : reader.GetInt64(4), reader.IsDBNull(5) ? null : reader.GetInt64(5),
        JsonSerializer.Deserialize<InboxEmailContent>(reader.GetString(6))!, reader.GetFieldValue<DateTimeOffset>(7),
        reader.GetBoolean(8), reader.GetString(9), reader.IsDBNull(10) ? null : reader.GetGuid(10),
        reader.IsDBNull(11) ? null : reader.GetInt64(11));

    public async Task<IReadOnlyList<InboxContact>> ContactsAsync(IReadOnlyList<string> emails,Guid? ownerUserId,CancellationToken token)
    {
        var context=tenant.RequireCurrent();
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SELECT normalized_email,name,type FROM lead_management.prospects
            WHERE company_id=@companyId AND (@ownerUserId IS NULL OR owner_user_id=@ownerUserId)
              AND normalized_email IN(SELECT value FROM OPENJSON(@emails));
            """,("@companyId",context.CompanyId),("@ownerUserId",context.ResolveOwnerUserId(ownerUserId)),("@emails",JsonSerializer.Serialize(emails)));
        var rows=new List<InboxContact>(); await using var reader=await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token))rows.Add(new(reader.GetString(0),reader.GetString(1),reader.GetString(2)));
        return rows;
    }

    public async Task<IReadOnlyList<InboxCampaignActivity>> CampaignActivityAsync(long prospectId,CancellationToken token)
    {
        var context=tenant.RequireCurrent();
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SELECT c.id,c.name,c.status,e.status,e.current_step,
                COUNT(DISTINCT m.id),COUNT(DISTINCT CASE WHEN m.status='sent' THEN m.id END),MAX(m.sent_at),
                COUNT(DISTINCT CASE WHEN t.event_type='open' THEN t.id END),
                COUNT(DISTINCT CASE WHEN t.event_type='click' THEN t.id END),
                COALESCE(MAX(CASE WHEN t.event_type='open' THEN t.occurred_at END),MAX(m.sent_at),e.created_at),
                COALESCE(b.email_address,'Unassigned')
            FROM lead_management.campaign_enrollments e
            JOIN lead_management.campaigns c ON c.company_id=e.company_id AND c.id=e.campaign_id
            JOIN lead_management.prospects p ON p.company_id=e.company_id AND p.id=e.prospect_id
            LEFT JOIN lead_management.campaign_messages m ON m.company_id=e.company_id AND m.enrollment_id=e.id
            LEFT JOIN lead_management.campaign_tracking_events t ON t.company_id=m.company_id AND t.message_id=m.id
            LEFT JOIN app_config.mailpool_mailboxes b ON b.company_id=e.company_id AND b.id=e.mailbox_id
            WHERE e.company_id=@companyId AND e.prospect_id=@prospectId
              AND (@ownerUserId IS NULL OR (c.owner_user_id=@ownerUserId AND p.owner_user_id=@ownerUserId))
            GROUP BY c.id,c.name,c.status,e.status,e.current_step,e.created_at,b.email_address
            ORDER BY MAX(m.sent_at) DESC,c.id DESC;
            """,("@companyId",context.CompanyId),("@ownerUserId",context.OwnerUserIdFilter),("@prospectId",prospectId));
        var rows=new List<InboxCampaignActivity>(); await using var reader=await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token))rows.Add(new(reader.GetInt64(0),reader.GetString(1),reader.GetString(2),reader.GetString(3),
            reader.GetByte(4),reader.GetInt32(5),reader.GetInt32(6),reader.IsDBNull(7)?null:reader.GetFieldValue<DateTimeOffset>(7),
            reader.GetInt32(8),reader.GetInt32(9),reader.GetFieldValue<DateTimeOffset>(10),reader.GetString(11)));
        return rows;
    }

    public async Task<InboxWorkspaceResponse> WorkspaceAsync(Guid? mailboxId, int limit, DateTimeOffset? before,
        long? beforeId, CancellationToken token)
    {
        var companyId = tenant.RequireCurrent().CompanyId;
        await using var connection = await Open(token);
        await using var command = Command(connection, $"""
            SELECT TOP(@limit) m.id,m.sender,m.subject,m.preview,m.received_at,m.is_read,m.has_attachments,
                m.is_delivery_failure,m.failed_recipient,m.failure_reason,m.is_permanent_failure,m.mailbox_id,b.email_address
            FROM lead_management.inbox_messages m
            JOIN app_config.mailpool_mailboxes b ON b.id=m.mailbox_id AND b.company_id=m.company_id
            WHERE m.company_id=@companyId AND b.status='connected' AND m.folder='inbox' AND m.is_deleted=0
              AND (@mailboxId IS NULL OR m.mailbox_id=@mailboxId)
              AND (@before IS NULL OR m.received_at<@before OR (m.received_at=@before AND m.id<@beforeId))
            ORDER BY m.received_at DESC,m.id DESC;
            """, ("@companyId",companyId),("@mailboxId",mailboxId),("@limit",limit+1),
            ("@before",before),("@beforeId",beforeId ?? long.MaxValue));
        var items = new List<MailboxMessageSummaryResponse>();
        await using (var reader = await command.ExecuteReaderAsync(token))
        {
            while (await reader.ReadAsync(token))
            {
                items.Add(new(reader.GetInt64(0),reader.GetString(1),reader.GetString(2),reader.GetString(3),
                    reader.GetFieldValue<DateTimeOffset>(4),reader.GetBoolean(5),reader.GetBoolean(6),reader.GetBoolean(7),
                    reader.IsDBNull(8)?null:reader.GetString(8),reader.IsDBNull(9)?null:reader.GetString(9),
                    reader.GetBoolean(10),reader.GetGuid(11),reader.GetString(12)));
            }
        }
        var states = await StatesAsync(connection, companyId, mailboxId, token);
        return new(true,items.Take(limit).ToArray(),states,items.Count>limit);
    }

    private static async Task<IReadOnlyList<InboxFolderState>> StatesAsync(SqlConnection connection, Guid companyId,
        Guid? mailboxId, CancellationToken token)
    {
        await using var command = Command(connection,"""
            SELECT b.id,f.folder,s.folder_path,s.uid_validity,COALESCE(s.last_uid,0),s.backfill_before_uid,
                   COALESCE(s.initial_sync_complete,CAST(0 AS bit)),s.last_synced_at,s.last_reconciled_at,s.last_error
            FROM app_config.mailpool_mailboxes b CROSS JOIN (VALUES('inbox'),('sent')) f(folder)
            LEFT JOIN lead_management.inbox_folder_sync s ON s.company_id=b.company_id AND s.mailbox_id=b.id AND s.folder=f.folder
            WHERE b.company_id=@companyId AND b.status='connected' AND (@mailboxId IS NULL OR b.id=@mailboxId);
            """,("@companyId",companyId),("@mailboxId",mailboxId));
        var states = new List<InboxFolderState>();
        await using var reader = await command.ExecuteReaderAsync(token);
        while (await reader.ReadAsync(token)) states.Add(new(reader.GetGuid(0),reader.GetString(1),
            reader.IsDBNull(2)?null:reader.GetString(2),reader.IsDBNull(3)?null:reader.GetInt64(3),reader.GetInt64(4),
            reader.IsDBNull(5)?null:reader.GetInt64(5),reader.GetBoolean(6),
            reader.IsDBNull(7)?null:reader.GetFieldValue<DateTimeOffset>(7),reader.IsDBNull(8)?null:reader.GetFieldValue<DateTimeOffset>(8),
            reader.IsDBNull(9)?null:reader.GetString(9)));
        return states;
    }

    public async Task<StoredInboxEmail?> FindAsync(Guid mailboxId, long id, CancellationToken token) =>
        await FindAsync(tenant.RequireCurrent().CompanyId,mailboxId,id,token);

    public async Task<StoredInboxEmail?> FindAsync(Guid companyId, Guid mailboxId, long id, CancellationToken token)
    {
        await using var connection = await Open(token);
        await using var command = Command(connection,$"""
            SELECT {Columns} FROM lead_management.inbox_messages m
            JOIN app_config.mailpool_mailboxes b ON b.id=m.mailbox_id AND b.company_id=m.company_id
            WHERE m.company_id=@companyId AND m.mailbox_id=@mailboxId AND m.id=@id AND m.is_deleted=0 AND b.status='connected';
            """,("@companyId",companyId),("@mailboxId",mailboxId),("@id",id));
        await using var reader = await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token)?Read(reader):null;
    }

    public async Task<MailboxMessageResponse?> ConversationAsync(Guid mailboxId,long id,CancellationToken token)
    {
        var original = await FindAsync(mailboxId,id,token);
        if (original is null) return null;
        await QueueReadAsync(original,token);
        await using var connection = await Open(token);
        await using var command = Command(connection,$"""
            SELECT {Columns} FROM lead_management.inbox_messages m
            WHERE m.company_id=@companyId AND m.mailbox_id=@mailboxId AND m.is_deleted=0
              AND (m.thread_key=(SELECT thread_key FROM lead_management.inbox_messages WHERE company_id=@companyId AND mailbox_id=@mailboxId AND id=@id) OR m.reply_to_id=@id OR m.id=@id)
            ORDER BY m.received_at,m.id;
            """,("@companyId",original.CompanyId),("@mailboxId",mailboxId),("@id",id));
        var messages = new List<InboxThreadMessage>();
        await using var reader = await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token))
        {
            var row=Read(reader); var content=row.Content;
            messages.Add(new(row.Id,content.From,content.Body,content.HtmlBody,row.ReceivedAt,row.Folder=="sent",row.DeliveryStatus));
        }
        var c=original.Content;
        return new(original.Id,c.From,c.To,c.Cc,c.Subject,c.Body,c.HtmlBody,original.ReceivedAt,true,c.HasAttachments,
            c.IsDeliveryFailure,c.FailedRecipient,c.FailureReason,c.IsPermanentFailure,[],null,messages);
    }

    private async Task QueueReadAsync(StoredInboxEmail message,CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SET XACT_ABORT ON; BEGIN TRANSACTION;
            DECLARE @changed TABLE(id bigint);
            UPDATE lead_management.inbox_messages SET is_read=1,read_pending=1,updated_at=SYSUTCDATETIME()
            OUTPUT inserted.id INTO @changed
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND id=@id AND is_read=0;
            """+PublishChange+" COMMIT;",("@companyId",message.CompanyId),("@mailboxId",message.MailboxId),("@id",message.Id));
        await command.ExecuteNonQueryAsync(token);
    }

    public async Task<(StoredInboxEmail Email,bool Created)> CreateOutgoingAsync(Guid mailboxId,Guid requestId,
        long? replyToId,InboxEmailContent content,CancellationToken token)
    {
        var companyId=tenant.RequireCurrent().CompanyId;
        await using var connection=await Open(token);
        await using var command=Command(connection,$"""
            SET XACT_ABORT ON; BEGIN TRANSACTION;
            DECLARE @created bit=0;
            IF NOT EXISTS(SELECT 1 FROM lead_management.inbox_messages WITH(UPDLOCK,HOLDLOCK)
                WHERE company_id=@companyId AND mailbox_id=@mailboxId AND client_request_id=@requestId)
            BEGIN
                INSERT lead_management.inbox_messages(company_id,mailbox_id,folder,message_id,thread_key,content_json,
                    received_at,is_read,delivery_status,client_request_id,reply_to_id)
                SELECT @companyId,@mailboxId,'sent',@messageId,
                    COALESCE((SELECT thread_key FROM lead_management.inbox_messages WHERE company_id=@companyId AND mailbox_id=@mailboxId AND id=@replyToId),@thread),@content,SYSUTCDATETIME(),1,'sending',@requestId,@replyToId
                WHERE EXISTS(SELECT 1 FROM app_config.mailpool_mailboxes WHERE company_id=@companyId AND id=@mailboxId AND status='connected');
                IF @@ROWCOUNT=1 SET @created=1;
            END;
            SELECT {Columns},@created FROM lead_management.inbox_messages m
            WHERE m.company_id=@companyId AND m.mailbox_id=@mailboxId AND m.client_request_id=@requestId;
            COMMIT;
            """,("@companyId",companyId),("@mailboxId",mailboxId),("@requestId",requestId),("@replyToId",replyToId),
            ("@messageId",content.MessageId),("@thread",ThreadKey(content)),("@content",JsonSerializer.Serialize(content)));
        await using var reader=await command.ExecuteReaderAsync(token);
        if(!await reader.ReadAsync(token))throw new InvalidOperationException("The mailbox is no longer connected.");
        return (Read(reader),reader.GetBoolean(12));
    }

    public async Task SetDeliveryAsync(StoredInboxEmail message,string status,CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SET XACT_ABORT ON; BEGIN TRANSACTION;
            DECLARE @changed TABLE(id bigint);
            UPDATE lead_management.inbox_messages SET delivery_status=@status,updated_at=SYSUTCDATETIME()
            OUTPUT inserted.id INTO @changed
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND id=@id AND delivery_status<>'sent';
            """+PublishChange+" COMMIT;",("@companyId",message.CompanyId),("@mailboxId",message.MailboxId),("@id",message.Id),("@status",status));
        await command.ExecuteNonQueryAsync(token);
    }

    public async Task<IReadOnlyList<(Guid CompanyId,Guid MailboxId)>> DueMailboxesAsync(CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SELECT b.company_id,b.id FROM app_config.mailpool_mailboxes b
            JOIN auth.companies c ON c.id=b.company_id AND c.status='active'
            LEFT JOIN lead_management.inbox_folder_sync s ON s.company_id=b.company_id AND s.mailbox_id=b.id AND s.folder='inbox'
            WHERE b.status='connected' AND (s.next_attempt_at IS NULL OR s.next_attempt_at<=SYSUTCDATETIME())
              AND (s.lease_until IS NULL OR s.lease_until<SYSUTCDATETIME());
            """);
        var rows=new List<(Guid,Guid)>();
        await using var reader=await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token))rows.Add((reader.GetGuid(0),reader.GetGuid(1)));
        return rows;
    }

    public async Task<bool> AcquireAsync(Guid companyId,Guid mailboxId,Guid lease,CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SET XACT_ABORT ON; BEGIN TRANSACTION;
            INSERT lead_management.inbox_folder_sync(company_id,mailbox_id,folder)
            SELECT @companyId,@mailboxId,f.folder FROM (VALUES('inbox'),('sent')) f(folder)
            WHERE NOT EXISTS(SELECT 1 FROM lead_management.inbox_folder_sync WITH(UPDLOCK,HOLDLOCK)
                WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=f.folder);
            UPDATE lead_management.inbox_folder_sync SET lease_token=@lease,lease_until=DATEADD(second,120,SYSUTCDATETIME())
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder='inbox'
              AND next_attempt_at<=SYSUTCDATETIME() AND (lease_until IS NULL OR lease_until<SYSUTCDATETIME());
            SELECT @@ROWCOUNT; COMMIT;
            """,("@companyId",companyId),("@mailboxId",mailboxId),("@lease",lease));
        return Convert.ToInt32(await command.ExecuteScalarAsync(token))==1;
    }

    public async Task<InboxFolderState> PrepareFolderAsync(Guid companyId,Guid mailboxId,string folder,
        string path,long validity,CancellationToken token,byte[]? sourceKey=null)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SET XACT_ABORT ON; BEGIN TRANSACTION;
            IF EXISTS(SELECT 1 FROM lead_management.inbox_folder_sync WITH(UPDLOCK,HOLDLOCK)
                WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=@folder
                  AND (uid_validity<>@validity OR folder_path<>@path OR source_key<>@sourceKey))
            BEGIN
                UPDATE lead_management.inbox_messages SET is_deleted=1,updated_at=SYSUTCDATETIME()
                WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=@folder AND provider_uid IS NOT NULL;
                UPDATE lead_management.inbox_folder_sync SET last_uid=0,backfill_before_uid=NULL,
                    initial_sync_complete=0,last_reconciled_at=NULL
                WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=@folder;
            END;
            UPDATE lead_management.inbox_folder_sync SET folder_path=@path,uid_validity=@validity,source_key=@sourceKey
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=@folder;
            COMMIT;
            """,("@companyId",companyId),("@mailboxId",mailboxId),("@folder",folder),("@path",path),("@validity",validity),("@sourceKey",sourceKey??new byte[32]));
        await command.ExecuteNonQueryAsync(token);
        return (await StatesAsync(connection,companyId,mailboxId,token)).Single(s=>s.Folder==folder);
    }

    public async Task StoreBatchAsync(Guid companyId,Guid mailboxId,string folder,long validity,
        IReadOnlyList<StoredInboxEmail> emails,long lastUid,long? backfillBefore,bool complete,Guid lease,CancellationToken token)
    {
        var batch=emails.Select(m=>new { Uid=m.ProviderUid, Content=m.Content, MessageId=m.Content.MessageId,
            Thread=Convert.ToHexString(ThreadKey(m.Content)),Date=m.ReceivedAt,Read=m.IsRead });
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SET XACT_ABORT ON; BEGIN TRANSACTION;
            IF NOT EXISTS(SELECT 1 FROM lead_management.inbox_folder_sync WITH(UPDLOCK,HOLDLOCK)
                WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder='inbox'
                  AND lease_token=@lease AND lease_until>SYSUTCDATETIME()) THROW 50001,'Inbox sync lease expired.',1;
            DECLARE @changed TABLE(id bigint);
            DECLARE @batch TABLE(uid bigint,message_id nvarchar(998) COLLATE Latin1_General_100_BIN2,thread_key binary(32),content_json nvarchar(max),received_at datetimeoffset,is_read bit);
            INSERT @batch SELECT Uid,MessageId,CONVERT(binary(32),Thread,2),Content,Date,ReadFlag
            FROM OPENJSON(@json) WITH(Uid bigint,MessageId nvarchar(998),Thread varchar(64),Content nvarchar(max) AS JSON,Date datetimeoffset,ReadFlag bit '$.Read');
            UPDATE m SET provider_uid=b.uid,uid_validity=@validity,content_json=b.content_json,message_id=b.message_id,
                thread_key=b.thread_key,received_at=b.received_at,is_read=CASE WHEN m.read_pending=1 THEN m.is_read ELSE b.is_read END,
                is_deleted=0,delivery_status=CASE WHEN @folder='sent' THEN 'sent' ELSE 'received' END,updated_at=SYSUTCDATETIME()
            OUTPUT inserted.id INTO @changed
            FROM lead_management.inbox_messages m WITH(UPDLOCK,HOLDLOCK) JOIN @batch b
              ON (m.provider_uid=b.uid AND m.uid_validity=@validity)
              OR (m.client_request_id IS NOT NULL AND m.message_id=b.message_id AND (m.provider_uid IS NULL OR m.is_deleted=1))
            WHERE m.company_id=@companyId AND m.mailbox_id=@mailboxId AND m.folder=@folder;
            INSERT lead_management.inbox_messages(company_id,mailbox_id,folder,uid_validity,provider_uid,message_id,thread_key,
                content_json,received_at,is_read,delivery_status)
            OUTPUT inserted.id INTO @changed
            SELECT @companyId,@mailboxId,@folder,@validity,b.uid,b.message_id,b.thread_key,b.content_json,b.received_at,b.is_read,
                CASE WHEN @folder='sent' THEN 'sent' ELSE 'received' END
            FROM @batch b WHERE NOT EXISTS(SELECT 1 FROM lead_management.inbox_messages m WITH(UPDLOCK,HOLDLOCK)
                WHERE m.company_id=@companyId AND m.mailbox_id=@mailboxId AND m.folder=@folder AND m.uid_validity=@validity AND m.provider_uid=b.uid);
            DECLARE @parents TABLE(id bigint PRIMARY KEY);
            DECLARE @next TABLE(id bigint);
            INSERT @parents SELECT DISTINCT id FROM @changed;
            INSERT @parents SELECT DISTINCT p.id
            FROM lead_management.inbox_messages child JOIN @changed referenced ON referenced.id=child.id
            JOIN lead_management.inbox_messages p ON p.company_id=child.company_id AND p.mailbox_id=child.mailbox_id AND p.message_key=child.parent_key
            WHERE child.company_id=@companyId AND child.mailbox_id=@mailboxId AND p.is_deleted=0
              AND NOT EXISTS(SELECT 1 FROM @parents existing WHERE existing.id=p.id);
            DECLARE @pass int=0;
            -- shortcut: cap ancestry repair at 100 hops to bound malformed cycles; revisit for verified deeper chains without References.
            WHILE @pass<100 AND EXISTS(SELECT 1 FROM @parents)
            BEGIN
                DELETE FROM @next;
                UPDATE child SET thread_key=parent.thread_key
                OUTPUT inserted.id INTO @next
                FROM lead_management.inbox_messages child
                CROSS APPLY(SELECT TOP(1) p.thread_key FROM lead_management.inbox_messages p
                    JOIN @parents changed ON changed.id=p.id
                    WHERE p.company_id=@companyId AND p.mailbox_id=@mailboxId AND p.is_deleted=0
                      AND p.message_key=child.parent_key
                      AND p.message_id=JSON_VALUE(child.content_json,'$.InReplyTo') COLLATE Latin1_General_100_BIN2
                    ORDER BY p.id DESC) parent
                WHERE child.company_id=@companyId AND child.mailbox_id=@mailboxId AND child.is_deleted=0
                  AND child.thread_key<>parent.thread_key;
                INSERT @changed SELECT id FROM @next;
                DELETE FROM @parents;
                INSERT @parents SELECT DISTINCT id FROM @next;
                SET @pass=@pass+1;
            END;
            UPDATE lead_management.inbox_folder_sync SET last_uid=@lastUid,backfill_before_uid=@backfill,
                initial_sync_complete=@complete,last_synced_at=SYSUTCDATETIME(),last_error=NULL
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=@folder;
            """+PublishChange+" COMMIT;",("@companyId",companyId),("@mailboxId",mailboxId),("@folder",folder),
            ("@validity",validity),("@lease",lease),("@json",JsonSerializer.Serialize(batch)),("@lastUid",lastUid),
            ("@backfill",backfillBefore),("@complete",complete));
        await command.ExecuteNonQueryAsync(token);
    }

    public async Task<IReadOnlyList<(long Id,uint Uid)>> PendingReadsAsync(Guid companyId,Guid mailboxId,string folder,long validity,CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SELECT id,provider_uid FROM lead_management.inbox_messages
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=@folder AND uid_validity=@validity
              AND read_pending=1 AND is_deleted=0 AND provider_uid IS NOT NULL;
            """,("@companyId",companyId),("@mailboxId",mailboxId),("@folder",folder),("@validity",validity));
        var rows=new List<(long,uint)>(); await using var reader=await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token))rows.Add((reader.GetInt64(0),checked((uint)reader.GetInt64(1))));
        return rows;
    }

    public async Task<IReadOnlyList<StoredInboxEmail>> PendingSentCopiesAsync(Guid companyId,Guid mailboxId,CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,$"""
            SELECT TOP(25) {Columns} FROM lead_management.inbox_messages m
            WHERE m.company_id=@companyId AND m.mailbox_id=@mailboxId AND m.folder='sent'
              AND m.provider_uid IS NULL AND m.client_request_id IS NOT NULL AND m.delivery_status='sent'
            ORDER BY m.id;
            """,("@companyId",companyId),("@mailboxId",mailboxId));
        var rows=new List<StoredInboxEmail>(); await using var reader=await command.ExecuteReaderAsync(token);
        while(await reader.ReadAsync(token))rows.Add(Read(reader));
        return rows;
    }

    public async Task CompleteReadsAsync(Guid companyId,Guid mailboxId,IReadOnlyList<long> ids,CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            UPDATE lead_management.inbox_messages SET read_pending=0
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND id IN(SELECT value FROM OPENJSON(@ids));
            """,("@companyId",companyId),("@mailboxId",mailboxId),("@ids",JsonSerializer.Serialize(ids)));
        await command.ExecuteNonQueryAsync(token);
    }

    public async Task ReconcileAsync(Guid companyId,Guid mailboxId,string folder,long validity,
        IReadOnlyList<(uint Uid,bool Seen)> flags,CancellationToken token)
    {
        var json=JsonSerializer.Serialize(flags.Select(f=>new { f.Uid,f.Seen }));
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            SET XACT_ABORT ON; BEGIN TRANSACTION;
            DECLARE @changed TABLE(id bigint);
            DECLARE @observed TABLE(uid bigint PRIMARY KEY,seen bit);
            INSERT @observed SELECT Uid,Seen FROM OPENJSON(@flags) WITH(Uid bigint,Seen bit);
            UPDATE m SET is_deleted=CASE WHEN f.uid IS NULL THEN 1 ELSE 0 END,
                is_read=CASE WHEN m.read_pending=1 THEN m.is_read ELSE COALESCE(f.seen,m.is_read) END,updated_at=SYSUTCDATETIME()
            OUTPUT inserted.id INTO @changed
            FROM lead_management.inbox_messages m LEFT JOIN @observed f ON f.uid=m.provider_uid
            WHERE m.company_id=@companyId AND m.mailbox_id=@mailboxId AND m.folder=@folder AND m.uid_validity=@validity
              AND ((f.uid IS NULL AND m.is_deleted=0) OR (f.uid IS NOT NULL AND (m.is_deleted=1 OR (m.read_pending=0 AND m.is_read<>f.seen))));
            UPDATE lead_management.inbox_folder_sync SET last_reconciled_at=SYSUTCDATETIME()
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=@folder;
            UPDATE lead_management.inbox_messages SET delivery_status='unknown'
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder='sent'
              AND delivery_status='sending' AND updated_at<DATEADD(minute,-5,SYSUTCDATETIME());
            """+PublishChange+" COMMIT;",("@companyId",companyId),("@mailboxId",mailboxId),("@folder",folder),
            ("@validity",validity),("@flags",json));
        await command.ExecuteNonQueryAsync(token);
    }

    public async Task FolderErrorAsync(Guid companyId,Guid mailboxId,string folder,string error,CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            UPDATE lead_management.inbox_folder_sync SET last_error=@error
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder=@folder;
            """,("@companyId",companyId),("@mailboxId",mailboxId),("@folder",folder),("@error",error));
        await command.ExecuteNonQueryAsync(token);
    }

    public async Task ReleaseAsync(Guid companyId,Guid mailboxId,Guid lease,bool failed,CancellationToken token)
    {
        await using var connection=await Open(token);
        await using var command=Command(connection,"""
            UPDATE lead_management.inbox_folder_sync SET lease_token=NULL,lease_until=NULL,
                failure_count=CASE WHEN @failed=1 THEN failure_count+1 ELSE 0 END,
                next_attempt_at=DATEADD(second,CASE WHEN @failed=1 THEN
                    CASE WHEN failure_count<5 THEN 30*POWER(2,failure_count) ELSE 900 END ELSE 10 END,SYSUTCDATETIME())
            WHERE company_id=@companyId AND mailbox_id=@mailboxId AND folder='inbox' AND lease_token=@lease;
            """,("@companyId",companyId),("@mailboxId",mailboxId),("@lease",lease),("@failed",failed));
        await command.ExecuteNonQueryAsync(token);
    }
}
