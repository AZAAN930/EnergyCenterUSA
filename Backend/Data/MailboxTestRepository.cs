using System.Data;
using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class MailboxTestRepository(SqlConnectionFactory factory)
{
    public async Task<long?> CreateAsync(Guid mailboxId,Guid actor,CreateMailboxTestRequest request,CancellationToken token)
    {
        const string sql="""
            SET XACT_ABORT ON;
            BEGIN TRANSACTION;
            DECLARE @company uniqueidentifier,@email varchar(320),@runId bigint;
            SELECT @company=company_id,@email=email_address
            FROM app_config.mailpool_mailboxes WITH(UPDLOCK,HOLDLOCK)
            WHERE id=@mailboxId AND status='connected';
            IF @company IS NULL BEGIN ROLLBACK; SELECT CAST(NULL AS bigint); RETURN; END;
            INSERT lead_management.mailbox_test_runs(company_id,mailbox_id,mailbox_email,created_by,subject,body,tracked_url,link_label)
            VALUES(@company,@mailboxId,@email,@actor,@subject,@body,@trackedUrl,@linkLabel);
            SET @runId=SCOPE_IDENTITY();
            INSERT lead_management.mailbox_test_messages(run_id,company_id,recipient_email,tracking_token)
            SELECT @runId,@company,LOWER(LTRIM(RTRIM([value]))),NEWID() FROM OPENJSON(@recipients);
            COMMIT;
            SELECT @runId;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@mailboxId",mailboxId);command.Parameters.AddWithValue("@actor",actor);
        command.Parameters.Add("@subject",SqlDbType.NVarChar,500).Value=request.Subject.Trim();
        command.Parameters.Add("@body",SqlDbType.NVarChar,-1).Value=request.Body.Trim();
        command.Parameters.Add("@trackedUrl",SqlDbType.NVarChar,2048).Value=(object?)request.TrackedUrl?.Trim()??DBNull.Value;
        command.Parameters.Add("@linkLabel",SqlDbType.NVarChar,200).Value=(object?)request.LinkLabel?.Trim()??DBNull.Value;
        command.Parameters.Add("@recipients",SqlDbType.NVarChar,-1).Value=System.Text.Json.JsonSerializer.Serialize(request.Recipients);
        var result=await command.ExecuteScalarAsync(token);return result is DBNull or null?null:Convert.ToInt64(result);
    }

    public async Task<IReadOnlyList<MailboxTestSummaryResponse>> ListAsync(Guid mailboxId,CancellationToken token)
    {
        var rows=new List<MailboxTestSummaryResponse>();
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var command=new SqlCommand(SummarySql+" WHERE run.mailbox_id=@mailboxId ORDER BY run.created_at DESC OFFSET 0 ROWS FETCH NEXT 20 ROWS ONLY;",connection);
        command.Parameters.AddWithValue("@mailboxId",mailboxId);
        await using var reader=await command.ExecuteReaderAsync(token);while(await reader.ReadAsync(token))rows.Add(ReadSummary(reader));return rows;
    }

    public async Task<MailboxTestDetailsResponse?> GetAsync(long id,Guid? mailboxId,CancellationToken token)
    {
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        var sql=SummarySql+" WHERE run.id=@id AND (@mailboxId IS NULL OR run.mailbox_id=@mailboxId);"+"""
            SELECT message.id,message.recipient_email,message.status,message.sent_at,
              CONVERT(bit,CASE WHEN message.first_opened_at IS NOT NULL THEN 1 ELSE 0 END),
              CONVERT(bit,CASE WHEN message.first_clicked_at IS NOT NULL THEN 1 ELSE 0 END),
              message.replied_at,message.bounced_at,message.unsubscribed_at,message.error_message,
              message.unsubscribe_feedback_code,message.unsubscribe_feedback_text,message.unsubscribe_feedback_at
            FROM lead_management.mailbox_test_messages message
            WHERE message.run_id=@id ORDER BY message.id;
            """;
        await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@id",id);command.Parameters.AddWithValue("@mailboxId",(object?)mailboxId??DBNull.Value);
        await using var reader=await command.ExecuteReaderAsync(token);if(!await reader.ReadAsync(token))return null;
        var summary=ReadSummary(reader);var subject=reader.GetString(17);var body=reader.GetString(18);var tracked=reader.IsDBNull(19)?null:reader.GetString(19);var label=reader.IsDBNull(20)?null:reader.GetString(20);
        var recipients=new List<MailboxTestRecipientResponse>();await reader.NextResultAsync(token);
        while(await reader.ReadAsync(token))recipients.Add(new(reader.GetInt64(0),reader.GetString(1),reader.GetString(2),reader.IsDBNull(3)?null:reader.GetFieldValue<DateTimeOffset>(3),reader.GetBoolean(4),reader.GetBoolean(5),reader.IsDBNull(6)?null:reader.GetFieldValue<DateTimeOffset>(6),reader.IsDBNull(7)?null:reader.GetFieldValue<DateTimeOffset>(7),reader.IsDBNull(8)?null:reader.GetFieldValue<DateTimeOffset>(8),reader.IsDBNull(9)?null:reader.GetString(9),reader.IsDBNull(10)?null:reader.GetString(10),reader.IsDBNull(11)?null:reader.GetString(11),reader.IsDBNull(12)?null:reader.GetFieldValue<DateTimeOffset>(12)));
        return new(summary,subject,body,tracked,label,recipients);
    }

    public async Task<MailboxTestClaim?> ClaimAsync(CancellationToken token)
    {
        const string sql="""
            DECLARE @now datetimeoffset=SYSUTCDATETIME(),@lease uniqueidentifier=NEWID();
            DECLARE @claimed table(id bigint,run_id bigint,lease_token uniqueidentifier);
            ;WITH next_message AS (SELECT TOP(1) * FROM lead_management.mailbox_test_messages WITH(UPDLOCK,READPAST,ROWLOCK)
                WHERE status='pending' OR (status='processing' AND lease_until<@now) ORDER BY id)
            UPDATE next_message SET status='processing',attempt_count=attempt_count+1,lease_token=@lease,lease_until=DATEADD(minute,2,@now),updated_at=@now
            OUTPUT inserted.id,inserted.run_id,inserted.lease_token INTO @claimed;
            UPDATE run SET status='running' FROM lead_management.mailbox_test_runs run JOIN @claimed claim ON claim.run_id=run.id WHERE run.status='queued';
            SELECT id,run_id,lease_token FROM @claimed;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);await using var reader=await command.ExecuteReaderAsync(token);
        return await reader.ReadAsync(token)?new(reader.GetInt64(0),reader.GetInt64(1),reader.GetGuid(2)):null;
    }

    public async Task<MailboxTestDelivery?> GetDeliveryAsync(MailboxTestClaim claim,CancellationToken token)
    {
        const string sql="""
            SELECT message.id,message.run_id,message.company_id,run.mailbox_id,message.recipient_email,message.tracking_token,
                   run.subject,run.body,run.tracked_url,run.link_label,message.attempt_count
            FROM lead_management.mailbox_test_messages message JOIN lead_management.mailbox_test_runs run ON run.id=message.run_id
            WHERE message.id=@id AND message.lease_token=@lease AND message.status='processing' AND run.mailbox_id IS NOT NULL;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@id",claim.MessageId);command.Parameters.AddWithValue("@lease",claim.LeaseToken);await using var r=await command.ExecuteReaderAsync(token);
        if(!await r.ReadAsync(token))return null;return new(r.GetInt64(0),r.GetInt64(1),r.GetGuid(2),r.GetGuid(3),r.GetString(4),r.GetGuid(5),r.GetString(6),r.GetString(7),r.IsDBNull(8)?null:r.GetString(8),r.IsDBNull(9)?null:r.GetString(9),r.GetInt16(10));
    }

    public Task MarkSentAsync(MailboxTestClaim claim,string providerId,CancellationToken token)=>FinishAsync(claim,"sent",providerId,null,token);
    public Task MarkFailedAsync(MailboxTestClaim claim,string error,CancellationToken token)=>FinishAsync(claim,"failed",null,error,token);
    private async Task FinishAsync(MailboxTestClaim claim,string status,string? providerId,string? error,CancellationToken token)
    {
        const string sql="""
            DECLARE @run bigint;
            UPDATE lead_management.mailbox_test_messages SET status=@status,provider_message_id=@providerId,
              sent_at=CASE WHEN @status='sent' THEN SYSUTCDATETIME() ELSE sent_at END,failed_at=CASE WHEN @status='failed' THEN SYSUTCDATETIME() ELSE NULL END,
              error_message=@error,lease_token=NULL,lease_until=NULL,updated_at=SYSUTCDATETIME()
            WHERE id=@id AND lease_token=@lease;
            SELECT @run=run_id FROM lead_management.mailbox_test_messages WHERE id=@id;
            IF @run IS NOT NULL AND NOT EXISTS(SELECT 1 FROM lead_management.mailbox_test_messages WHERE run_id=@run AND status IN('pending','processing'))
              UPDATE lead_management.mailbox_test_runs SET status='completed',completed_at=COALESCE(completed_at,SYSUTCDATETIME()) WHERE id=@run;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@id",claim.MessageId);command.Parameters.AddWithValue("@lease",claim.LeaseToken);command.Parameters.AddWithValue("@status",status);command.Parameters.Add("@providerId",SqlDbType.NVarChar,255).Value=(object?)providerId??DBNull.Value;command.Parameters.Add("@error",SqlDbType.NVarChar,1000).Value=(object?)error?[..Math.Min(error.Length,1000)]??DBNull.Value;await command.ExecuteNonQueryAsync(token);
    }

    public async Task<MailboxTestTrackingContext?> TrackingContextAsync(Guid token,string? ip,CancellationToken cancellationToken)
    {
        const string sql="""
            SELECT message.id,message.run_id,message.sent_at,run.tracked_url,
              (SELECT COUNT(DISTINCT recent.message_id) FROM lead_management.mailbox_test_tracking_requests recent
               WHERE recent.ip_address=@ip AND recent.message_id<>message.id AND recent.occurred_at>=DATEADD(minute,-1,SYSUTCDATETIME()))
            FROM lead_management.mailbox_test_messages message JOIN lead_management.mailbox_test_runs run ON run.id=message.run_id
            WHERE message.tracking_token=@token AND message.sent_at IS NOT NULL;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(cancellationToken);await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@token",token);command.Parameters.Add("@ip",SqlDbType.VarChar,64).Value=(object?)ip??DBNull.Value;await using var r=await command.ExecuteReaderAsync(cancellationToken);
        return await r.ReadAsync(cancellationToken)?new(r.GetInt64(0),r.GetInt64(1),r.GetFieldValue<DateTimeOffset>(2),r.IsDBNull(3)?null:r.GetString(3),r.GetInt32(4)):null;
    }

    public async Task RecordTrackingAsync(MailboxTestTrackingContext context,string eventType,string? ip,string userAgent,string classification,string reason,CancellationToken token)
    {
        const string sql="""
            SET XACT_ABORT ON;
            BEGIN TRANSACTION;
            INSERT lead_management.mailbox_test_tracking_requests(run_id,message_id,event_type,ip_address,user_agent,classification,classification_reason)
            VALUES(@run,@message,@event,@ip,@agent,@classification,@reason);
            UPDATE lead_management.mailbox_test_messages SET
              first_opened_at=CASE WHEN @classification='accepted' AND @event='open' THEN COALESCE(first_opened_at,SYSUTCDATETIME()) ELSE first_opened_at END,
              first_clicked_at=CASE WHEN @classification='accepted' AND @event='click' THEN COALESCE(first_clicked_at,SYSUTCDATETIME()) ELSE first_clicked_at END,
              accepted_click_count=accepted_click_count+CASE WHEN @classification='accepted' AND @event='click' THEN 1 ELSE 0 END,
              automated_request_count=automated_request_count+CASE WHEN @classification='machine' THEN 1 ELSE 0 END,
              uncertain_request_count=uncertain_request_count+CASE WHEN @classification='uncertain' THEN 1 ELSE 0 END,
              updated_at=SYSUTCDATETIME()
            WHERE id=@message;
            COMMIT;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@run",context.RunId);command.Parameters.AddWithValue("@message",context.MessageId);command.Parameters.AddWithValue("@event",eventType);command.Parameters.Add("@ip",SqlDbType.VarChar,64).Value=(object?)ip??DBNull.Value;command.Parameters.Add("@agent",SqlDbType.NVarChar,500).Value=userAgent;command.Parameters.AddWithValue("@classification",classification);command.Parameters.AddWithValue("@reason",reason);await command.ExecuteNonQueryAsync(token);
    }

    public async Task<bool> MarkUnsubscribedAsync(Guid token,CancellationToken cancellationToken)
    {await using var c=factory.CreateConnection();await c.OpenAsync(cancellationToken);await using var cmd=new SqlCommand("UPDATE lead_management.mailbox_test_messages SET status='unsubscribed',unsubscribed_at=COALESCE(unsubscribed_at,SYSUTCDATETIME()),updated_at=SYSUTCDATETIME() WHERE tracking_token=@token AND sent_at IS NOT NULL AND status<>'bounced'; SELECT CONVERT(bit,CASE WHEN EXISTS(SELECT 1 FROM lead_management.mailbox_test_messages WHERE tracking_token=@token AND unsubscribed_at IS NOT NULL) THEN 1 ELSE 0 END);",c);cmd.Parameters.AddWithValue("@token",token);return (bool)(await cmd.ExecuteScalarAsync(cancellationToken)??false);}

    public async Task<bool> SaveUnsubscribeFeedbackAsync(Guid token,string code,string? text,CancellationToken cancellationToken)
    {await using var c=factory.CreateConnection();await c.OpenAsync(cancellationToken);await using var cmd=new SqlCommand("UPDATE lead_management.mailbox_test_messages SET unsubscribe_feedback_code=@code,unsubscribe_feedback_text=@text,unsubscribe_feedback_at=SYSUTCDATETIME(),updated_at=SYSUTCDATETIME() WHERE tracking_token=@token AND unsubscribed_at IS NOT NULL;",c);cmd.Parameters.AddWithValue("@token",token);cmd.Parameters.AddWithValue("@code",code);cmd.Parameters.AddWithValue("@text",(object?)text??DBNull.Value);return await cmd.ExecuteNonQueryAsync(cancellationToken)>0;}

    public async Task<MailboxTestUnsubscribeBranding?> GetUnsubscribeBrandingAsync(Guid token,CancellationToken cancellationToken)
    {const string sql="SELECT company.name,company.logo_data_url,COALESCE(company.dashboard_theme,'emerald') FROM lead_management.mailbox_test_messages message JOIN auth.companies company ON company.id=message.company_id WHERE message.tracking_token=@token AND message.sent_at IS NOT NULL AND company.status<>'deactivated';";await using var c=factory.CreateConnection();await c.OpenAsync(cancellationToken);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@token",token);await using var reader=await cmd.ExecuteReaderAsync(cancellationToken);return await reader.ReadAsync(cancellationToken)?new(reader.GetString(0),reader.IsDBNull(1)?null:reader.GetString(1),reader.GetString(2)):null;}

    public async Task ClearExpiredTrackingAsync(CancellationToken token)
    {await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand("DELETE TOP(5000) FROM lead_management.mailbox_test_tracking_requests WHERE occurred_at<DATEADD(day,-90,SYSUTCDATETIME());",c);await cmd.ExecuteNonQueryAsync(token);}

    public async Task MarkSignalAsync(Guid companyId,Guid mailboxId,CampaignMailboxSignal signal,CancellationToken token)
    {
        var email=signal.IsBounce?signal.FailedRecipient:signal.SenderEmail;if(string.IsNullOrWhiteSpace(email)&&signal.RelatedMessageIds.Count==0)return;
        const string sql="""
            ;WITH matched AS
            (
              SELECT message.id,ROW_NUMBER() OVER(ORDER BY message.sent_at DESC,message.id DESC) AS email_rank
              FROM lead_management.mailbox_test_messages message JOIN lead_management.mailbox_test_runs run ON run.id=message.run_id
              WHERE message.company_id=@company AND run.mailbox_id=@mailbox AND message.sent_at<=@received
                AND message.status IN('sent','replied') AND
                ((JSON_QUERY(@ids)<>'[]' AND message.provider_message_id IN(SELECT [value] FROM OPENJSON(@ids)))
                  OR (JSON_QUERY(@ids)='[]' AND message.recipient_email=@email))
            )
            UPDATE message SET status=CASE WHEN @bounce=1 THEN 'bounced' ELSE 'replied' END,
              bounced_at=CASE WHEN @bounce=1 THEN COALESCE(bounced_at,@received) ELSE bounced_at END,
              replied_at=CASE WHEN @bounce=0 THEN COALESCE(replied_at,@received) ELSE replied_at END,
              first_opened_at=CASE WHEN @bounce=0 THEN COALESCE(first_opened_at,@received) ELSE first_opened_at END,
              updated_at=SYSUTCDATETIME()
            FROM lead_management.mailbox_test_messages message JOIN matched ON matched.id=message.id
            WHERE JSON_QUERY(@ids)<>'[]' OR matched.email_rank=1;
            """;
        await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);cmd.Parameters.AddWithValue("@company",companyId);cmd.Parameters.AddWithValue("@mailbox",mailboxId);cmd.Parameters.AddWithValue("@bounce",signal.IsBounce);cmd.Parameters.AddWithValue("@received",signal.ReceivedAt);cmd.Parameters.AddWithValue("@email",(object?)email??DBNull.Value);cmd.Parameters.Add("@ids",SqlDbType.NVarChar,-1).Value=System.Text.Json.JsonSerializer.Serialize(signal.RelatedMessageIds);await cmd.ExecuteNonQueryAsync(token);
    }

    private const string SummarySql="""
        SELECT run.id,run.mailbox_id,run.mailbox_email,run.status,run.created_at,run.completed_at,
          (SELECT COUNT_BIG(*) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id),
          (SELECT COUNT_BIG(*) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id AND message.sent_at IS NOT NULL),
          (SELECT COUNT_BIG(*) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id AND message.first_opened_at IS NOT NULL),
          (SELECT COUNT_BIG(*) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id AND message.replied_at IS NOT NULL),
          (SELECT COUNT_BIG(*) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id AND message.bounced_at IS NOT NULL),
          (SELECT COUNT_BIG(*) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id AND message.unsubscribed_at IS NOT NULL),
          (SELECT COUNT_BIG(*) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id AND message.status NOT IN('pending','processing')),
          (SELECT COUNT_BIG(*) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id AND message.first_clicked_at IS NOT NULL),
          (SELECT COALESCE(SUM(CONVERT(bigint,message.accepted_click_count)),0) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id),
          (SELECT COALESCE(SUM(CONVERT(bigint,message.automated_request_count)),0) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id),
          (SELECT COALESCE(SUM(CONVERT(bigint,message.uncertain_request_count)),0) FROM lead_management.mailbox_test_messages message WHERE message.run_id=run.id),
          run.subject,run.body,run.tracked_url,run.link_label
        FROM lead_management.mailbox_test_runs run
        """;
    private static MailboxTestSummaryResponse ReadSummary(SqlDataReader r)=>new(r.GetInt64(0),r.IsDBNull(1)?null:r.GetGuid(1),r.GetString(2),r.GetString(3),r.GetFieldValue<DateTimeOffset>(4),r.IsDBNull(5)?null:r.GetFieldValue<DateTimeOffset>(5),r.GetInt64(6),r.GetInt64(7),r.GetInt64(8),r.GetInt64(9),r.GetInt64(10),r.GetInt64(11),r.GetInt64(12),r.GetInt64(13),r.GetInt64(14),r.GetInt64(15),r.GetInt64(16));
}

public sealed record MailboxTestUnsubscribeBranding(string Name,string? LogoDataUrl,string Theme);

public sealed record MailboxTestClaim(long MessageId,long RunId,Guid LeaseToken);
public sealed record MailboxTestDelivery(long MessageId,long RunId,Guid CompanyId,Guid MailboxId,string Recipient,Guid TrackingToken,string Subject,string Body,string? TrackedUrl,string? LinkLabel,short AttemptCount);
public sealed record MailboxTestTrackingContext(long MessageId,long RunId,DateTimeOffset SentAt,string? TrackedUrl,int RecentMessagesFromAddress);
