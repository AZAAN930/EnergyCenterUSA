using System.Data;
using System.Text.Json;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class CampaignMessageRepository(SqlConnectionFactory factory)
{
    public async Task StopAsync(Guid companyId,long prospectId,string status,string reason,CancellationToken token)
    {
        const string sql="""
            DECLARE @now datetimeoffset=SYSUTCDATETIME();
            DECLARE @stopped table(campaign_id bigint,enrollment_id bigint);
            UPDATE lead_management.campaign_enrollments
            SET status=@status,next_send_at=NULL,stop_reason=@reason,completed_at=@now
            OUTPUT inserted.campaign_id,inserted.id INTO @stopped(campaign_id,enrollment_id)
            WHERE company_id=@companyId AND prospect_id=@prospectId
              AND (status='active' OR (status='completed' AND @status IN ('replied','bounced','unsubscribed')));
            IF @status='replied'
            BEGIN
                UPDATE lead_management.prospects
                SET status=CASE WHEN status IN('Queued','Email Sent') THEN 'Email Opened' ELSE status END,
                    opened_at=COALESCE(opened_at,@now),updated_at=@now
                WHERE company_id=@companyId AND id=@prospectId;
                ;WITH latest_sent AS
                (
                    SELECT message.*,ROW_NUMBER() OVER(PARTITION BY message.enrollment_id ORDER BY message.sent_at DESC,message.id DESC) AS message_rank
                    FROM lead_management.campaign_messages message
                    JOIN @stopped stopped ON stopped.enrollment_id=message.enrollment_id
                    WHERE message.company_id=@companyId AND message.status='sent'
                )
                INSERT lead_management.campaign_tracking_events(company_id,campaign_id,message_id,event_type,target_url,occurred_at,user_agent)
                SELECT company_id,campaign_id,id,'open',N'',@now,N'Prospect reply'
                FROM latest_sent message
                WHERE message_rank=1 AND NOT EXISTS(
                    SELECT 1 FROM lead_management.campaign_tracking_events existing WITH(UPDLOCK,HOLDLOCK)
                    WHERE existing.message_id=message.id AND existing.event_type='open' AND existing.target_url=N'');
            END;
            UPDATE message SET status='cancelled',lease_token=NULL,lease_until=NULL,
                error_message=@reason,updated_at=@now
            FROM lead_management.campaign_messages message
            JOIN @stopped stopped ON stopped.enrollment_id=message.enrollment_id
            WHERE message.company_id=@companyId AND message.status IN('pending','processing');
            UPDATE campaign SET status='completed',updated_at=@now
            FROM lead_management.campaigns campaign
            WHERE campaign.company_id=@companyId AND campaign.status='running'
              AND campaign.id IN(SELECT campaign_id FROM @stopped)
              AND NOT EXISTS(SELECT 1 FROM lead_management.campaign_enrollments enrollment
                  WHERE enrollment.company_id=campaign.company_id AND enrollment.campaign_id=campaign.id AND enrollment.status='active');
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        try
        {
            await using var command=new SqlCommand(sql,connection,transaction);
            command.Parameters.AddWithValue("@companyId",companyId);command.Parameters.AddWithValue("@prospectId",prospectId);
            command.Parameters.Add("@status",SqlDbType.VarChar,20).Value=status;
            command.Parameters.Add("@reason",SqlDbType.NVarChar,500).Value=reason;
            await command.ExecuteNonQueryAsync(token);await transaction.CommitAsync(token);
        }
        catch{await transaction.RollbackAsync(CancellationToken.None);throw;}
    }

    public async Task StopByEmailAsync(Guid companyId,string email,string status,string reason,CancellationToken token)
    {
        const string sql="SELECT id FROM lead_management.prospects WHERE company_id=@companyId AND normalized_email=LOWER(LTRIM(RTRIM(@email)));";
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@companyId",companyId);command.Parameters.AddWithValue("@email",email);
        var prospectId=await command.ExecuteScalarAsync(token);
        if(prospectId is long id)await StopAsync(companyId,id,status,reason,token);
    }

    public async Task<IReadOnlyList<CampaignMailboxScan>> GetMailboxScansAsync(CancellationToken token)
    {
        const string sql="""
            SELECT mailbox.company_id,mailbox.id,CASE WHEN COALESCE(mailbox_cursor.parser_version,1)<3 THEN 0 ELSE COALESCE(mailbox_cursor.last_uid,0) END
            FROM app_config.mailpool_mailboxes mailbox
            LEFT JOIN lead_management.campaign_mailbox_cursors mailbox_cursor ON mailbox_cursor.company_id=mailbox.company_id AND mailbox_cursor.mailbox_id=mailbox.id
            WHERE mailbox.status='connected' AND (EXISTS(
                SELECT 1
                FROM lead_management.campaign_enrollments enrollment
                JOIN lead_management.campaigns campaign
                  ON campaign.company_id=enrollment.company_id AND campaign.id=enrollment.campaign_id
                WHERE enrollment.company_id=mailbox.company_id
                  AND enrollment.mailbox_id=mailbox.id
                  AND campaign.status IN ('running','paused','completed','cancelled')
                  AND EXISTS(
                      SELECT 1 FROM lead_management.campaign_messages message
                      WHERE message.company_id=campaign.company_id
                        AND message.campaign_id=campaign.id
                        AND message.enrollment_id=enrollment.id
                        AND message.status='sent'))
                OR EXISTS(
                    SELECT 1 FROM lead_management.mailbox_test_runs test_run
                    JOIN lead_management.mailbox_test_messages test_message ON test_message.run_id=test_run.id
                    WHERE test_run.company_id=mailbox.company_id AND test_run.mailbox_id=mailbox.id
                      AND test_message.sent_at IS NOT NULL));
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);
        await using var reader=await command.ExecuteReaderAsync(token);var result=new List<CampaignMailboxScan>();
        while(await reader.ReadAsync(token))result.Add(new(reader.GetGuid(0),reader.GetGuid(1),checked((uint)reader.GetInt64(2))));
        return result;
    }

    public async Task<IReadOnlyList<long>> FindSignalProspectsAsync(Guid companyId,Guid mailboxId,IReadOnlyList<string> messageIds,string? email,DateTimeOffset receivedAt,CancellationToken token)
    {
        const string sql="""
            SELECT DISTINCT enrollment.prospect_id
            FROM lead_management.campaign_enrollments enrollment
            JOIN lead_management.campaigns campaign ON campaign.company_id=enrollment.company_id AND campaign.id=enrollment.campaign_id
            JOIN lead_management.prospects prospect ON prospect.company_id=enrollment.company_id AND prospect.id=enrollment.prospect_id
            WHERE enrollment.company_id=@companyId AND enrollment.status IN ('active','completed') AND enrollment.mailbox_id=@mailboxId AND campaign.launched_at<=@receivedAt
              AND ((@messageIds IS NOT NULL AND EXISTS(
                    SELECT 1 FROM lead_management.campaign_messages message
                    JOIN OPENJSON(@messageIds) ids ON ids.[value]=message.provider_message_id
                    WHERE message.company_id=enrollment.company_id AND message.enrollment_id=enrollment.id))
                OR (@email IS NOT NULL AND prospect.normalized_email=LOWER(LTRIM(RTRIM(@email))) AND EXISTS(
                    SELECT 1 FROM lead_management.campaign_messages sent
                    WHERE sent.company_id=enrollment.company_id AND sent.enrollment_id=enrollment.id
                      AND sent.status='sent' AND sent.sent_at<=@receivedAt)));
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",companyId);command.Parameters.AddWithValue("@mailboxId",mailboxId);
        command.Parameters.Add("@messageIds",SqlDbType.NVarChar,-1).Value=messageIds.Count==0?DBNull.Value:System.Text.Json.JsonSerializer.Serialize(messageIds);
        command.Parameters.AddWithValue("@email",(object?)email??DBNull.Value);command.Parameters.AddWithValue("@receivedAt",receivedAt);
        await using var reader=await command.ExecuteReaderAsync(token);var result=new List<long>();while(await reader.ReadAsync(token))result.Add(reader.GetInt64(0));return result;
    }

    public async Task AdvanceMailboxCursorAsync(CampaignMailboxScan scan,uint lastUid,CancellationToken token)
    {
        const string sql="""
            MERGE lead_management.campaign_mailbox_cursors WITH(HOLDLOCK) AS target
            USING(SELECT @companyId company_id,@mailboxId mailbox_id) source
            ON source.company_id=target.company_id AND source.mailbox_id=target.mailbox_id
            WHEN MATCHED THEN UPDATE SET last_uid=CASE WHEN target.last_uid<@lastUid THEN @lastUid ELSE target.last_uid END,parser_version=3,updated_at=SYSUTCDATETIME()
            WHEN NOT MATCHED THEN INSERT(company_id,mailbox_id,last_uid,parser_version) VALUES(@companyId,@mailboxId,@lastUid,3);
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);
        command.Parameters.AddWithValue("@companyId",scan.CompanyId);command.Parameters.AddWithValue("@mailboxId",scan.MailboxId);command.Parameters.AddWithValue("@lastUid",checked((long)lastUid));await command.ExecuteNonQueryAsync(token);
    }

    public async Task<IReadOnlyList<CampaignMessageClaim>> ClaimDueAsync(int batchSize, TimeSpan leaseDuration, CancellationToken token)
    {
        const string sql = """
            DECLARE @now datetimeoffset=SYSUTCDATETIME(),@leaseToken uniqueidentifier=NEWID();
            DECLARE @enrollmentId bigint,@mailboxId uniqueidentifier;

            UPDATE lead_management.campaigns
            SET status='running',launched_at=COALESCE(launched_at,@now),updated_at=@now
            WHERE status='scheduled' AND scheduled_at<=@now;

            UPDATE enrollment SET mailbox_id=NULL
            FROM lead_management.campaign_enrollments enrollment
            JOIN lead_management.campaigns campaign
              ON campaign.company_id=enrollment.company_id AND campaign.id=enrollment.campaign_id
            JOIN app_config.mailpool_mailboxes assigned
              ON assigned.company_id=enrollment.company_id AND assigned.id=enrollment.mailbox_id
            WHERE enrollment.status='active' AND campaign.status='running'
              AND NOT EXISTS(
                  SELECT 1 FROM lead_management.campaign_messages sent
                  WHERE sent.company_id=enrollment.company_id AND sent.enrollment_id=enrollment.id
                    AND sent.status='sent')
              AND (assigned.status<>'connected' OR assigned.daily_sending_limit<=(
                  SELECT COUNT_BIG(*)
                  FROM lead_management.campaign_messages used
                  JOIN lead_management.campaign_enrollments used_enrollment
                    ON used_enrollment.company_id=used.company_id AND used_enrollment.id=used.enrollment_id
                  WHERE used.company_id=enrollment.company_id AND used_enrollment.mailbox_id=assigned.id
                    AND (used.status='sent' AND used.sent_at>=CONVERT(date,@now)
                      OR used.status='processing' AND used.lease_until>=@now)))
              AND EXISTS(
                  SELECT 1
                  FROM lead_management.campaign_mailboxes alternative
                  JOIN app_config.mailpool_mailboxes mailbox
                    ON mailbox.company_id=alternative.company_id AND mailbox.id=alternative.mailbox_id
                   AND mailbox.status='connected'
                  WHERE alternative.company_id=enrollment.company_id
                    AND alternative.campaign_id=enrollment.campaign_id AND alternative.is_active=1
                    AND alternative.mailbox_id<>assigned.id
                    AND mailbox.daily_sending_limit>(
                        SELECT COUNT_BIG(*)
                        FROM lead_management.campaign_messages used
                        JOIN lead_management.campaign_enrollments used_enrollment
                          ON used_enrollment.company_id=used.company_id AND used_enrollment.id=used.enrollment_id
                        WHERE used.company_id=enrollment.company_id AND used_enrollment.mailbox_id=mailbox.id
                          AND (used.status='sent' AND used.sent_at>=CONVERT(date,@now)
                            OR used.status='processing' AND used.lease_until>=@now)));

            SELECT TOP (1) @enrollmentId=enrollment.id,@mailboxId=eligible.mailbox_id
            FROM lead_management.campaign_messages message WITH (UPDLOCK,READPAST,ROWLOCK)
            JOIN lead_management.campaign_enrollments enrollment WITH (UPDLOCK,ROWLOCK)
              ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
            JOIN lead_management.campaigns campaign WITH (UPDLOCK,HOLDLOCK)
              ON campaign.company_id=message.company_id AND campaign.id=message.campaign_id
            JOIN auth.companies company WITH (UPDLOCK,HOLDLOCK) ON company.id=message.company_id AND company.status='active'
            CROSS APPLY (
                SELECT TOP (1) selected.mailbox_id
                FROM lead_management.campaign_mailboxes selected WITH (UPDLOCK,HOLDLOCK)
                JOIN app_config.mailpool_mailboxes mailbox WITH (UPDLOCK,HOLDLOCK)
                  ON mailbox.company_id=selected.company_id AND mailbox.id=selected.mailbox_id
                 AND mailbox.status='connected'
                OUTER APPLY (
                    SELECT MAX(CASE
                        WHEN used.status='sent' THEN used.sent_at
                        WHEN used.status='processing' AND used.lease_until>=@now THEN used.updated_at
                    END) last_used_at
                    FROM lead_management.campaign_messages used
                    JOIN lead_management.campaign_enrollments used_enrollment
                      ON used_enrollment.company_id=used.company_id
                     AND used_enrollment.campaign_id=used.campaign_id
                     AND used_enrollment.id=used.enrollment_id
                    WHERE used.company_id=message.company_id
                      AND used_enrollment.mailbox_id=selected.mailbox_id
                ) usage
                WHERE selected.company_id=message.company_id AND selected.campaign_id=message.campaign_id
                  AND selected.is_active=1
                  AND mailbox.daily_sending_limit > (
                    SELECT COUNT_BIG(*)
                    FROM lead_management.campaign_messages used
                    JOIN lead_management.campaign_enrollments used_enrollment
                      ON used_enrollment.company_id=used.company_id
                     AND used_enrollment.campaign_id=used.campaign_id
                     AND used_enrollment.id=used.enrollment_id
                    WHERE used.company_id=message.company_id AND used_enrollment.mailbox_id=selected.mailbox_id
                      AND (used.status='sent' AND used.sent_at>=CONVERT(date,@now)
                        OR used.status='processing' AND used.lease_until>=@now))
                  AND (campaign.min_send_interval_seconds=0 OR NOT EXISTS(
                    SELECT 1
                    FROM lead_management.campaign_messages recent
                    JOIN lead_management.campaign_enrollments recent_enrollment
                      ON recent_enrollment.company_id=recent.company_id
                     AND recent_enrollment.campaign_id=recent.campaign_id
                     AND recent_enrollment.id=recent.enrollment_id
                    WHERE recent.company_id=message.company_id AND recent_enrollment.mailbox_id=selected.mailbox_id
                      AND (recent.status='sent' AND recent.sent_at>=DATEADD(second,-campaign.min_send_interval_seconds,@now)
                        OR recent.status='processing' AND recent.lease_until>=@now)))
                ORDER BY CASE WHEN usage.last_used_at IS NULL THEN 0 ELSE 1 END,
                         usage.last_used_at,selected.selection_order
            ) eligible
            WHERE enrollment.mailbox_id IS NULL AND enrollment.status='active'
              AND campaign.status='running' AND message.status='pending'
              AND message.scheduled_at<=@now AND message.attempt_count<20
              AND campaign.daily_send_limit > (
                SELECT COUNT_BIG(*) FROM lead_management.campaign_messages used
                WHERE used.company_id=message.company_id AND used.campaign_id=message.campaign_id
                  AND (used.status='sent' AND used.sent_at>=CONVERT(date,@now)
                    OR used.status='processing' AND used.lease_until>=@now))
              AND company.daily_email_limit > (
                SELECT COUNT_BIG(*) FROM lead_management.campaign_messages used
                WHERE used.company_id=message.company_id
                  AND (used.status='sent' AND used.sent_at>=CONVERT(date,@now)
                    OR used.status='processing' AND used.lease_until>=@now))
            ORDER BY message.scheduled_at,message.id;

            IF @enrollmentId IS NOT NULL
                UPDATE lead_management.campaign_enrollments
                SET mailbox_id=@mailboxId
                WHERE id=@enrollmentId AND mailbox_id IS NULL;

            ;WITH candidates AS (
                SELECT message.id,message.company_id,message.campaign_id,enrollment.mailbox_id,
                       campaign.daily_send_limit,campaign.min_send_interval_seconds,
                       company.daily_email_limit,mailbox.daily_sending_limit,
                       ROW_NUMBER() OVER(PARTITION BY message.company_id ORDER BY message.scheduled_at,message.id) company_rank,
                       ROW_NUMBER() OVER(PARTITION BY message.company_id,message.campaign_id ORDER BY message.scheduled_at,message.id) campaign_rank,
                       ROW_NUMBER() OVER(PARTITION BY message.company_id,enrollment.mailbox_id ORDER BY message.scheduled_at,message.id) mailbox_rank,
                       message.scheduled_at
                FROM lead_management.campaign_messages message WITH (UPDLOCK,READPAST,ROWLOCK)
                JOIN lead_management.campaign_enrollments enrollment ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
                JOIN lead_management.campaigns campaign WITH (UPDLOCK,HOLDLOCK) ON campaign.company_id=message.company_id AND campaign.id=message.campaign_id
                JOIN auth.companies company WITH (UPDLOCK,HOLDLOCK) ON company.id=message.company_id AND company.status='active'
                JOIN lead_management.campaign_mailboxes selected_mailbox
                  ON selected_mailbox.company_id=message.company_id AND selected_mailbox.campaign_id=message.campaign_id
                 AND selected_mailbox.mailbox_id=enrollment.mailbox_id
                JOIN app_config.mailpool_mailboxes mailbox WITH (UPDLOCK,HOLDLOCK) ON mailbox.id=enrollment.mailbox_id AND mailbox.company_id=message.company_id AND mailbox.status='connected'
                WHERE message.scheduled_at<=@now AND message.attempt_count<20
                  AND (message.status='pending' OR (message.status='processing' AND message.lease_until<@now))
                  AND enrollment.status='active' AND campaign.status='running'
            ), due AS (
                SELECT TOP (@batchSize) candidate.id
                FROM candidates candidate
                WHERE candidate.campaign_rank <= candidate.daily_send_limit - (
                    SELECT COUNT_BIG(*)
                    FROM lead_management.campaign_messages sent
                    WHERE sent.company_id=candidate.company_id AND sent.campaign_id=candidate.campaign_id
                      AND (sent.status='sent' AND sent.sent_at>=CONVERT(date,@now)
                        OR sent.status='processing' AND sent.lease_until>=@now)
                  )
                  AND candidate.company_rank <= candidate.daily_email_limit - (
                    SELECT COUNT_BIG(*)
                    FROM lead_management.campaign_messages company_sent
                    WHERE company_sent.company_id=candidate.company_id
                      AND (company_sent.status='sent' AND company_sent.sent_at>=CONVERT(date,@now)
                        OR company_sent.status='processing' AND company_sent.lease_until>=@now)
                  )
                  AND candidate.mailbox_rank <= candidate.daily_sending_limit - (
                    SELECT COUNT_BIG(*)
                    FROM lead_management.campaign_messages mailbox_sent
                    JOIN lead_management.campaign_enrollments mailbox_enrollment
                      ON mailbox_enrollment.company_id=mailbox_sent.company_id
                     AND mailbox_enrollment.campaign_id=mailbox_sent.campaign_id
                     AND mailbox_enrollment.id=mailbox_sent.enrollment_id
                    WHERE mailbox_sent.company_id=candidate.company_id
                      AND mailbox_enrollment.mailbox_id=candidate.mailbox_id
                      AND (mailbox_sent.status='sent' AND mailbox_sent.sent_at>=CONVERT(date,@now)
                        OR mailbox_sent.status='processing' AND mailbox_sent.lease_until>=@now)
                  )
                  AND candidate.campaign_rank <= (
                    SELECT COALESCE(SUM(selected.daily_sending_limit),0)
                    FROM lead_management.campaign_mailboxes campaign_mailbox
                    JOIN app_config.mailpool_mailboxes selected
                      ON selected.company_id=campaign_mailbox.company_id AND selected.id=campaign_mailbox.mailbox_id
                     AND selected.status='connected'
                    WHERE campaign_mailbox.company_id=candidate.company_id AND campaign_mailbox.campaign_id=candidate.campaign_id
                      AND campaign_mailbox.is_active=1
                  ) - (
                    SELECT COUNT_BIG(*)
                    FROM lead_management.campaign_messages selected_sent
                    JOIN lead_management.campaign_enrollments selected_enrollment
                      ON selected_enrollment.company_id=selected_sent.company_id
                     AND selected_enrollment.campaign_id=selected_sent.campaign_id
                     AND selected_enrollment.id=selected_sent.enrollment_id
                    JOIN lead_management.campaign_mailboxes campaign_mailbox
                      ON campaign_mailbox.company_id=selected_sent.company_id
                     AND campaign_mailbox.campaign_id=candidate.campaign_id
                     AND campaign_mailbox.mailbox_id=selected_enrollment.mailbox_id
                    WHERE selected_sent.company_id=candidate.company_id
                      AND campaign_mailbox.is_active=1
                      AND (selected_sent.status='sent' AND selected_sent.sent_at>=CONVERT(date,@now)
                        OR selected_sent.status='processing' AND selected_sent.lease_until>=@now)
                  )
                  AND (candidate.min_send_interval_seconds=0 OR NOT EXISTS(
                    SELECT 1
                    FROM lead_management.campaign_messages recent
                    JOIN lead_management.campaign_enrollments recent_enrollment
                      ON recent_enrollment.company_id=recent.company_id AND recent_enrollment.campaign_id=recent.campaign_id AND recent_enrollment.id=recent.enrollment_id
                    WHERE recent.company_id=candidate.company_id
                      AND recent_enrollment.mailbox_id=candidate.mailbox_id
                      AND (recent.status='sent'
                           AND recent.sent_at>=DATEADD(second,-candidate.min_send_interval_seconds,@now)
                        OR recent.status='processing' AND recent.lease_until>=@now)
                  ))
                ORDER BY candidate.scheduled_at,candidate.id
            )
            UPDATE message SET status='processing',lease_token=@leaseToken,
                lease_until=DATEADD(second,@leaseSeconds,@now),attempt_count=attempt_count+1,
                updated_at=@now,error_message=NULL
            OUTPUT inserted.id,inserted.lease_token
            FROM lead_management.campaign_messages message JOIN due ON due.id=message.id;
            """;
        await using var connection=factory.CreateConnection();
        await connection.OpenAsync(token);
        await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        try
        {
            await using var command=new SqlCommand(sql,connection,transaction);
            command.Parameters.AddWithValue("@batchSize",batchSize);
            command.Parameters.AddWithValue("@leaseSeconds",checked((int)leaseDuration.TotalSeconds));
            await using var reader=await command.ExecuteReaderAsync(token);
            var claims=new List<CampaignMessageClaim>();
            while(await reader.ReadAsync(token)) claims.Add(new(reader.GetInt64(0),reader.GetGuid(1)));
            await reader.CloseAsync();
            await transaction.CommitAsync(token);
            return claims;
        }
        catch
        {
            await transaction.RollbackAsync(CancellationToken.None);
            throw;
        }
    }

    public async Task<CampaignMessageDelivery?> GetDeliveryAsync(CampaignMessageClaim claim,CancellationToken token)
    {
        const string sql="""
            SELECT message.id,message.company_id,message.enrollment_id,message.campaign_id,
                   enrollment.mailbox_id,campaign.status,enrollment.status,
                   prospect.id,prospect.display_id,prospect.name,prospect.type,prospect.phone,
                   prospect.normalized_email,prospect.address,prospect.website,prospect.zipcode,
                   prospect.status,prospect.created_at,prospect.updated_at,prospect.email_opted_out,
                   step.id,step.position,step.subject,step.html_body,step.plain_text_body,
                   CONVERT(bit,CASE WHEN EXISTS (
                       SELECT 1 FROM lead_management.unsubscribe_emails suppression
                       WHERE suppression.company_id=message.company_id
                         AND suppression.email=prospect.normalized_email COLLATE DATABASE_DEFAULT
                         AND suppression.resubscribed_at IS NULL) THEN 1 ELSE 0 END),
                   campaign.sending_timezone,campaign.sending_days,campaign.sending_start_time,
                   campaign.sending_end_time,message.attempt_count,campaign.track_opens,campaign.track_links,message.tracking_token,
                   (SELECT TOP (1) previous.provider_message_id
                    FROM lead_management.campaign_messages previous
                    JOIN lead_management.campaign_steps previous_step
                      ON previous_step.company_id=previous.company_id AND previous_step.id=previous.step_id
                    WHERE previous.enrollment_id=message.enrollment_id
                      AND previous.status='sent'
                      AND previous.provider_message_id IS NOT NULL
                      AND previous_step.position<step.position
                    ORDER BY previous_step.position DESC),prospect.custom_fields
            FROM lead_management.campaign_messages message
            JOIN lead_management.campaigns campaign ON campaign.company_id=message.company_id AND campaign.id=message.campaign_id
            JOIN lead_management.campaign_enrollments enrollment ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
            JOIN lead_management.prospects prospect ON prospect.company_id=message.company_id AND prospect.id=enrollment.prospect_id
            JOIN lead_management.campaign_steps step ON step.company_id=message.company_id AND step.id=message.step_id
            WHERE message.id=@id AND message.status='processing'
              AND message.lease_token=@leaseToken AND message.lease_until>SYSUTCDATETIME();
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);AddClaim(command,claim);
        await using var reader=await command.ExecuteReaderAsync(token);if(!await reader.ReadAsync(token))return null;
        return new(reader.GetInt64(0),reader.GetGuid(1),reader.GetInt64(2),reader.GetInt64(3),reader.GetGuid(4),reader.GetString(5),reader.GetString(6),reader.GetInt64(7),reader.GetString(8),reader.GetString(9),reader.GetString(10),reader.IsDBNull(11)?null:reader.GetString(11),reader.IsDBNull(12)?null:reader.GetString(12),reader.IsDBNull(13)?null:reader.GetString(13),reader.IsDBNull(14)?null:reader.GetString(14),reader.IsDBNull(15)?null:reader.GetString(15),reader.GetString(16),reader.GetFieldValue<DateTimeOffset>(17),reader.GetFieldValue<DateTimeOffset>(18),reader.GetBoolean(19),reader.GetInt64(20),reader.GetByte(21),reader.GetString(22),reader.GetString(23),reader.GetString(24),reader.GetBoolean(25),reader.GetString(26),reader.GetByte(27),TimeOnly.FromTimeSpan(reader.GetTimeSpan(28)),TimeOnly.FromTimeSpan(reader.GetTimeSpan(29)),reader.GetInt16(30),reader.GetBoolean(31),reader.GetBoolean(32),reader.IsDBNull(33)?null:reader.GetGuid(33),reader.IsDBNull(34)?null:reader.GetString(34),reader.IsDBNull(35)?null:JsonSerializer.Deserialize<Dictionary<string,string>>(reader.GetString(35)));
    }

    public async Task MarkSentAsync(CampaignMessageClaim claim,string providerMessageId,Guid? trackingToken,string subject,string htmlBody,CancellationToken token)
    {
        var schedule = await GetNextStepScheduleAsync(claim, token);
        var nextSendAt = schedule is null ? (DateTimeOffset?)null : Backend.Services.CampaignStepSchedule.Next(
            DateTimeOffset.UtcNow, schedule.TimeZoneId, schedule.Mode, schedule.DelayMinutes,
            schedule.DelayMaxMinutes, schedule.SendTimeStart, schedule.SendTimeEnd);
        await InTransactionAsync("""
        EXEC sys.sp_set_session_context @key=N'app.actor', @value=N'Campaign delivery';
        DECLARE @now datetimeoffset=SYSUTCDATETIME(),@companyId uniqueidentifier,@campaignId bigint,@enrollmentId bigint,@prospectId bigint,@position tinyint,@nextStepId bigint;
        SELECT @companyId=message.company_id,@campaignId=message.campaign_id,@enrollmentId=message.enrollment_id,@prospectId=enrollment.prospect_id,@position=step.position
        FROM lead_management.campaign_messages message WITH (UPDLOCK,ROWLOCK)
        JOIN lead_management.campaign_enrollments enrollment ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
        JOIN lead_management.campaign_steps step ON step.company_id=message.company_id AND step.id=message.step_id
        WHERE message.id=@id AND message.status='processing' AND message.lease_token=@leaseToken;
        IF @enrollmentId IS NULL RETURN;
        UPDATE lead_management.campaign_messages SET status='sent',provider_message_id=@providerMessageId,tracking_token=COALESCE(tracking_token,@trackingToken),sent_subject=@subject,sent_html_body=@htmlBody,sent_at=@now,failed_at=NULL,error_message=NULL,lease_token=NULL,lease_until=NULL,updated_at=@now WHERE id=@id AND lease_token=@leaseToken;
        UPDATE lead_management.prospects SET status='Email Sent',updated_at=@now WHERE company_id=@companyId AND id=@prospectId AND status='Queued';
        SELECT TOP (1) @nextStepId=id FROM lead_management.campaign_steps WHERE company_id=@companyId AND campaign_id=@campaignId AND position>@position ORDER BY position;
        IF @nextStepId IS NULL
            UPDATE lead_management.campaign_enrollments SET status='completed',current_step=@position,next_send_at=NULL,completed_at=@now,stop_reason=NULL WHERE id=@enrollmentId AND company_id=@companyId AND status='active';
        ELSE BEGIN
            INSERT lead_management.campaign_messages(company_id,campaign_id,enrollment_id,step_id,status,scheduled_at) VALUES(@companyId,@campaignId,@enrollmentId,@nextStepId,'pending',@nextSendAt);
            UPDATE lead_management.campaign_enrollments SET current_step=@position,next_send_at=@nextSendAt WHERE id=@enrollmentId AND company_id=@companyId AND status='active';
        END;
        IF NOT EXISTS(SELECT 1 FROM lead_management.campaign_enrollments WHERE company_id=@companyId AND campaign_id=@campaignId AND status='active')
            UPDATE lead_management.campaigns SET status='completed',updated_at=@now WHERE company_id=@companyId AND id=@campaignId AND status='running';
        """,claim,c=>{c.Parameters.Add("@providerMessageId",SqlDbType.NVarChar,255).Value=providerMessageId;c.Parameters.Add("@trackingToken",SqlDbType.UniqueIdentifier).Value=(object?)trackingToken??DBNull.Value;c.Parameters.Add("@subject",SqlDbType.NVarChar,-1).Value=subject;c.Parameters.Add("@htmlBody",SqlDbType.NVarChar,-1).Value=htmlBody;c.Parameters.Add("@nextSendAt",SqlDbType.DateTimeOffset).Value=(object?)nextSendAt??DBNull.Value;},token);
    }

    private async Task<CampaignNextStepSchedule?> GetNextStepScheduleAsync(CampaignMessageClaim claim,CancellationToken token)
    {
        const string sql="""
            SELECT next_step.delay_mode,next_step.delay_minutes,next_step.delay_max_minutes,
                   next_step.send_time_start,next_step.send_time_end,campaign.sending_timezone
            FROM lead_management.campaign_messages message
            JOIN lead_management.campaign_steps current_step ON current_step.company_id=message.company_id AND current_step.id=message.step_id
            JOIN lead_management.campaigns campaign ON campaign.company_id=message.company_id AND campaign.id=message.campaign_id
            CROSS APPLY(SELECT TOP(1) step.delay_mode,step.delay_minutes,step.delay_max_minutes,step.send_time_start,step.send_time_end
                        FROM lead_management.campaign_steps step
                        WHERE step.company_id=message.company_id AND step.campaign_id=message.campaign_id AND step.position>current_step.position
                        ORDER BY step.position) next_step
            WHERE message.id=@id AND message.status='processing' AND message.lease_token=@leaseToken;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);
        await using var command=new SqlCommand(sql,connection);AddClaim(command,claim);
        await using var reader=await command.ExecuteReaderAsync(token);if(!await reader.ReadAsync(token))return null;
        return new(reader.GetString(0),reader.GetInt32(1),reader.IsDBNull(2)?null:reader.GetInt32(2),
            reader.IsDBNull(3)?null:TimeOnly.FromTimeSpan(reader.GetTimeSpan(3)),reader.IsDBNull(4)?null:TimeOnly.FromTimeSpan(reader.GetTimeSpan(4)),reader.GetString(5));
    }

    public Task ReleaseAsync(CampaignMessageClaim claim,CancellationToken token)=>ExecuteAsync("UPDATE lead_management.campaign_messages SET status='pending',lease_token=NULL,lease_until=NULL,updated_at=SYSUTCDATETIME() WHERE id=@id AND status='processing' AND lease_token=@leaseToken;",claim,null,token);

    public Task PauseForDeliveryErrorAsync(CampaignMessageClaim claim,string error,CancellationToken token)=>InTransactionAsync("""
        DECLARE @now datetimeoffset=SYSUTCDATETIME(),@companyId uniqueidentifier,@campaignId bigint;
        SELECT @companyId=company_id,@campaignId=campaign_id
        FROM lead_management.campaign_messages WITH(UPDLOCK,ROWLOCK)
        WHERE id=@id AND status='processing' AND lease_token=@leaseToken;
        IF @campaignId IS NULL RETURN;
        UPDATE lead_management.campaign_messages
        SET status='pending',scheduled_at=@now,error_message=@error,
            lease_token=NULL,lease_until=NULL,updated_at=@now
        WHERE id=@id AND status='processing' AND lease_token=@leaseToken;
        UPDATE lead_management.campaigns
        SET status='paused',updated_at=@now
        WHERE company_id=@companyId AND id=@campaignId AND status='running';
        """,claim,c=>c.Parameters.Add("@error",SqlDbType.NVarChar,1000).Value=error[..Math.Min(error.Length,1000)],token);

    public Task RescheduleAsync(CampaignMessageClaim claim,DateTimeOffset scheduledAt,CancellationToken token)=>ExecuteAsync("UPDATE lead_management.campaign_messages SET status='pending',scheduled_at=@scheduledAt,lease_token=NULL,lease_until=NULL,updated_at=SYSUTCDATETIME() WHERE id=@id AND status='processing' AND lease_token=@leaseToken; UPDATE enrollment SET next_send_at=@scheduledAt FROM lead_management.campaign_enrollments enrollment JOIN lead_management.campaign_messages message ON message.enrollment_id=enrollment.id WHERE message.id=@id;",claim,c=>c.Parameters.AddWithValue("@scheduledAt",scheduledAt),token);

    public Task CancelAsync(CampaignMessageClaim claim,string? enrollmentStatus,string reason,CancellationToken token)=>InTransactionAsync("""
        DECLARE @now datetimeoffset=SYSUTCDATETIME(),@companyId uniqueidentifier,@campaignId bigint,@enrollmentId bigint;
        SELECT @companyId=company_id,@campaignId=campaign_id,@enrollmentId=enrollment_id FROM lead_management.campaign_messages WITH (UPDLOCK,ROWLOCK) WHERE id=@id AND status='processing' AND lease_token=@leaseToken;
        IF @enrollmentId IS NULL RETURN;
        UPDATE lead_management.campaign_messages SET status='cancelled',lease_token=NULL,lease_until=NULL,error_message=@reason,updated_at=@now WHERE id=@id AND lease_token=@leaseToken;
        IF @enrollmentStatus IS NOT NULL UPDATE lead_management.campaign_enrollments SET status=@enrollmentStatus,next_send_at=NULL,stop_reason=@reason,completed_at=@now WHERE company_id=@companyId AND id=@enrollmentId AND status='active';
        IF NOT EXISTS(SELECT 1 FROM lead_management.campaign_enrollments WHERE company_id=@companyId AND campaign_id=@campaignId AND status='active') UPDATE lead_management.campaigns SET status='completed',updated_at=@now WHERE company_id=@companyId AND id=@campaignId AND status='running';
        """,claim,c=>{c.Parameters.Add("@enrollmentStatus",SqlDbType.VarChar,20).Value=(object?)enrollmentStatus??DBNull.Value;c.Parameters.Add("@reason",SqlDbType.NVarChar,500).Value=reason;},token);

    public Task MarkFailedAsync(CampaignMessageClaim claim,string error,CancellationToken token)=>InTransactionAsync("""
        DECLARE @now datetimeoffset=SYSUTCDATETIME(),@companyId uniqueidentifier,@campaignId bigint,@enrollmentId bigint;
        SELECT @companyId=company_id,@campaignId=campaign_id,@enrollmentId=enrollment_id FROM lead_management.campaign_messages WITH (UPDLOCK,ROWLOCK) WHERE id=@id AND status='processing' AND lease_token=@leaseToken;
        IF @enrollmentId IS NULL RETURN;
        UPDATE lead_management.campaign_messages SET status='failed',failed_at=@now,error_message=@error,lease_token=NULL,lease_until=NULL,updated_at=@now WHERE id=@id AND lease_token=@leaseToken;
        UPDATE lead_management.campaign_enrollments SET status='failed',next_send_at=NULL,stop_reason=@error,completed_at=@now WHERE company_id=@companyId AND id=@enrollmentId AND status='active';
        IF NOT EXISTS(SELECT 1 FROM lead_management.campaign_enrollments WHERE company_id=@companyId AND campaign_id=@campaignId AND status='active') UPDATE lead_management.campaigns SET status='completed',updated_at=@now WHERE company_id=@companyId AND id=@campaignId AND status='running';
        """,claim,c=>c.Parameters.Add("@error",SqlDbType.NVarChar,1000).Value=error[..Math.Min(error.Length,1000)],token);

    public async Task<bool> RetryOrFailAsync(CampaignMessageClaim claim,string error,CancellationToken token)
    {
        const string sql="""
            DECLARE @attempt smallint,@now datetimeoffset=SYSUTCDATETIME();
            SELECT @attempt=attempt_count FROM lead_management.campaign_messages WITH(UPDLOCK,ROWLOCK)
            WHERE id=@id AND status='processing' AND lease_token=@leaseToken;
            IF @attempt IS NULL BEGIN SELECT CAST(0 AS bit); RETURN; END;
            IF @attempt<@maxAttempts BEGIN
                DECLARE @retryAt datetimeoffset=DATEADD(minute,POWER(2,@attempt-1),@now);
                UPDATE lead_management.campaign_messages SET status='pending',scheduled_at=@retryAt,error_message=@error,lease_token=NULL,lease_until=NULL,updated_at=@now WHERE id=@id AND lease_token=@leaseToken;
                UPDATE enrollment SET next_send_at=@retryAt FROM lead_management.campaign_enrollments enrollment JOIN lead_management.campaign_messages message ON message.enrollment_id=enrollment.id WHERE message.id=@id;
                SELECT CAST(1 AS bit); RETURN;
            END;
            SELECT CAST(0 AS bit);
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        try{await using var command=new SqlCommand(sql,connection,transaction);AddClaim(command,claim);command.Parameters.AddWithValue("@maxAttempts",Backend.Services.CampaignLimits.MaxDeliveryAttempts);command.Parameters.Add("@error",SqlDbType.NVarChar,1000).Value=error[..Math.Min(error.Length,1000)];var retry=(bool)(await command.ExecuteScalarAsync(token)??false);await transaction.CommitAsync(token);if(!retry)await MarkFailedAsync(claim,error,token);return retry;}
        catch{await transaction.RollbackAsync(CancellationToken.None);throw;}
    }

    public async Task<CampaignMessageMetrics> GetMetricsAsync(Guid? companyId,CancellationToken token)
    {
        const string sql="""
            SELECT COUNT_BIG(CASE WHEN status='pending' THEN 1 END),COUNT_BIG(CASE WHEN status='sent' THEN 1 END),
                   COUNT_BIG(CASE WHEN status='failed' THEN 1 END),
                   COUNT_BIG(CASE WHEN status='pending' AND scheduled_at<DATEADD(minute,-5,SYSUTCDATETIME()) THEN 1 END)
            FROM lead_management.campaign_messages WHERE @companyId IS NULL OR company_id=@companyId;
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@companyId",(object?)companyId??DBNull.Value);await using var reader=await command.ExecuteReaderAsync(token);await reader.ReadAsync(token);return new(reader.GetInt64(0),reader.GetInt64(1),reader.GetInt64(2),reader.GetInt64(3));
    }

    public async Task ClearExpiredErrorsAsync(CancellationToken token)
    {
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand("UPDATE lead_management.campaign_messages SET error_message=NULL WHERE error_message IS NOT NULL AND updated_at<DATEADD(day,-30,SYSUTCDATETIME());",connection);await command.ExecuteNonQueryAsync(token);
    }

    private async Task InTransactionAsync(string sql,CampaignMessageClaim claim,Action<SqlCommand>? configure,CancellationToken token)
    {
        await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var transaction=(SqlTransaction)await connection.BeginTransactionAsync(token);
        try{await using var command=new SqlCommand(sql,connection,transaction);AddClaim(command,claim);configure?.Invoke(command);await command.ExecuteNonQueryAsync(token);await transaction.CommitAsync(token);}
        catch{await transaction.RollbackAsync(CancellationToken.None);throw;}
    }
    private async Task ExecuteAsync(string sql,CampaignMessageClaim claim,Action<SqlCommand>? configure,CancellationToken token){await using var connection=factory.CreateConnection();await connection.OpenAsync(token);await using var command=new SqlCommand(sql,connection);AddClaim(command,claim);configure?.Invoke(command);await command.ExecuteNonQueryAsync(token);}
    private static void AddClaim(SqlCommand command,CampaignMessageClaim claim){command.Parameters.AddWithValue("@id",claim.MessageId);command.Parameters.AddWithValue("@leaseToken",claim.LeaseToken);}
}

public sealed record CampaignMessageClaim(long MessageId,Guid LeaseToken);
public sealed record CampaignMailboxScan(Guid CompanyId,Guid MailboxId,uint LastUid);
internal sealed record CampaignNextStepSchedule(string Mode,int DelayMinutes,int? DelayMaxMinutes,TimeOnly? SendTimeStart,TimeOnly? SendTimeEnd,string TimeZoneId);
public sealed record CampaignMessageDelivery(long MessageId,Guid CompanyId,long EnrollmentId,long CampaignId,Guid MailboxId,string CampaignStatus,string EnrollmentStatus,long ProspectId,string DisplayId,string ProspectName,string ProspectType,string? Phone,string? Email,string? Address,string? Website,string? Zipcode,string ProspectStatus,DateTimeOffset ProspectCreatedAt,DateTimeOffset ProspectUpdatedAt,bool EmailOptedOut,long StepId,byte Position,string Subject,string HtmlBody,string PlainTextBody,bool IsSuppressed,string SendingTimezone,byte SendingDays,TimeOnly SendingStartTime,TimeOnly SendingEndTime,short AttemptCount,bool TrackOpens,bool TrackLinks,Guid? TrackingToken,string? PreviousProviderMessageId,IReadOnlyDictionary<string,string>? CustomFields);
public sealed record CampaignMessageMetrics(long Pending,long Sent,long Failed,long Overdue);
