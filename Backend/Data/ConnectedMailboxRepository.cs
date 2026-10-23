using Backend.Contracts;
using Backend.Security;
using Backend.Services;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class ConnectedMailboxRepository(
    SqlConnectionFactory factory,
    ITenantContextAccessor tenantAccessor,
    MailboxCredentialProtector credentialProtector)
{
    public async Task<int?> GetCombinedDailySendingLimitAsync(
        IReadOnlyCollection<Guid> mailboxIds,
        CancellationToken cancellationToken)
    {
        if (mailboxIds.Count == 0) return null;

        var ids = mailboxIds.Distinct().ToArray();
        var parameterNames = ids.Select((_, index) => $"@mailbox{index}").ToArray();
        var sql = $"""
            SELECT COUNT_BIG(*),COALESCE(SUM(CAST(daily_sending_limit AS bigint)),0)
            FROM app_config.mailpool_mailboxes
            WHERE company_id=@companyId AND status='connected'
              AND id IN ({string.Join(',', parameterNames)});
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddCompany(command);
        for (var index = 0; index < ids.Length; index++)
            command.Parameters.AddWithValue(parameterNames[index], ids[index]);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        await reader.ReadAsync(cancellationToken);
        if (reader.GetInt64(0) != ids.Length) return null;
        return checked((int)reader.GetInt64(1));
    }

    public async Task<IReadOnlyList<ConnectedMailboxResponse>> GetAllAsync(
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT mailbox.id,mailbox.company_id,mailbox.email_address,mailbox.sender_name,
                   mailbox.imap_host,mailbox.imap_port,mailbox.imap_security,
                   mailbox.imap_username,mailbox.smtp_host,mailbox.smtp_port,mailbox.smtp_security,
                   mailbox.use_imap_credentials,mailbox.smtp_username,mailbox.status,
                   mailbox.tested_at,mailbox.created_at,mailbox.daily_sending_limit,
                   (SELECT COUNT(*) FROM lead_management.campaign_messages message
                    JOIN lead_management.campaign_enrollments enrollment
                      ON enrollment.id=message.enrollment_id AND enrollment.campaign_id=message.campaign_id AND enrollment.company_id=message.company_id
                    WHERE enrollment.mailbox_id=mailbox.id
                      AND (message.status='sent' AND message.sent_at>=CONVERT(date,SYSUTCDATETIME())
                        OR message.status='processing' AND message.lease_until>=SYSUTCDATETIME())),
                   company.daily_email_limit,
                   (SELECT COUNT(*) FROM lead_management.campaign_messages company_message
                    WHERE company_message.company_id=mailbox.company_id
                      AND (company_message.status='sent' AND company_message.sent_at>=CONVERT(date,SYSUTCDATETIME())
                        OR company_message.status='processing' AND company_message.lease_until>=SYSUTCDATETIME()))
            FROM app_config.mailpool_mailboxes mailbox
            JOIN auth.companies company ON company.id=mailbox.company_id
            WHERE mailbox.company_id=@companyId AND mailbox.status<>'removed'
            ORDER BY mailbox.email_address,mailbox.id;
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddCompany(command);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        var result = new List<ConnectedMailboxResponse>();
        while (await reader.ReadAsync(cancellationToken)) result.Add(Read(reader));
        return result;
    }

    public async Task<ConnectedMailboxResponse> CreateAsync(
        ConnectConnectedMailboxRequest request,
        Guid createdBy,
        CancellationToken cancellationToken)
    {
        const string sql = """
            SET XACT_ABORT ON;
            BEGIN TRANSACTION;

            DECLARE @mailboxId uniqueidentifier;
            IF @reconnectMailboxId IS NOT NULL
                SELECT @mailboxId=id
                FROM app_config.mailpool_mailboxes WITH (UPDLOCK,HOLDLOCK)
                WHERE id=@reconnectMailboxId AND company_id=@companyId
                  AND email_address=@email AND status<>'removed';
            ELSE
                SELECT @mailboxId=id
                FROM app_config.mailpool_mailboxes WITH (UPDLOCK,HOLDLOCK)
                WHERE company_id=@companyId AND email_address=@email;

            IF @reconnectMailboxId IS NOT NULL AND @mailboxId IS NULL
                THROW 51021,'The mailbox is no longer assigned to this company. Refresh and try again.',1;

            IF @mailboxId IS NULL
            BEGIN
                SET @mailboxId=@id;
                INSERT app_config.mailpool_mailboxes(
                    id,company_id,provider,email_address,sender_name,
                    imap_host,imap_port,imap_security,imap_username,imap_password_encrypted,
                    smtp_host,smtp_port,smtp_security,use_imap_credentials,smtp_username,
                    smtp_password_encrypted,status,tested_at,created_by,daily_sending_limit)
                VALUES(
                    @mailboxId,@companyId,'mailpool',@email,@senderName,
                    @imapHost,@imapPort,@imapSecurity,@imapUsername,@imapPassword,
                    @smtpHost,@smtpPort,@smtpSecurity,@useImapCredentials,@smtpUsername,
                    @smtpPassword,'connected',SYSUTCDATETIME(),@createdBy,@dailySendingLimit);
            END
            ELSE
            BEGIN
                UPDATE app_config.mailpool_mailboxes
                SET sender_name=@senderName,
                    imap_host=@imapHost,imap_port=@imapPort,imap_security=@imapSecurity,
                    imap_username=@imapUsername,imap_password_encrypted=@imapPassword,
                    smtp_host=@smtpHost,smtp_port=@smtpPort,smtp_security=@smtpSecurity,
                    use_imap_credentials=@useImapCredentials,smtp_username=@smtpUsername,
                    smtp_password_encrypted=@smtpPassword,status='connected',
                    tested_at=SYSUTCDATETIME(),daily_sending_limit=@dailySendingLimit,updated_at=SYSUTCDATETIME()
                WHERE id=@mailboxId AND company_id=@companyId;
            END;

            UPDATE message
            SET error_message=NULL,updated_at=SYSUTCDATETIME()
            FROM lead_management.campaign_messages message
            JOIN lead_management.campaign_enrollments enrollment
              ON enrollment.company_id=message.company_id AND enrollment.id=message.enrollment_id
            WHERE message.company_id=@companyId AND enrollment.mailbox_id=@mailboxId
              AND message.status='pending'
              AND message.error_message='Sending mailbox credentials could not be decrypted. Reconnect the mailbox before resuming.';

            COMMIT TRANSACTION;

            SELECT mailbox.id,mailbox.company_id,mailbox.email_address,mailbox.sender_name,
                   mailbox.imap_host,mailbox.imap_port,mailbox.imap_security,
                   mailbox.imap_username,mailbox.smtp_host,mailbox.smtp_port,mailbox.smtp_security,
                   mailbox.use_imap_credentials,mailbox.smtp_username,mailbox.status,
                   mailbox.tested_at,mailbox.created_at,mailbox.daily_sending_limit,
                   (SELECT COUNT(*) FROM lead_management.campaign_messages message
                    JOIN lead_management.campaign_enrollments enrollment
                      ON enrollment.id=message.enrollment_id AND enrollment.campaign_id=message.campaign_id AND enrollment.company_id=message.company_id
                    WHERE enrollment.mailbox_id=mailbox.id
                      AND (message.status='sent' AND message.sent_at>=CONVERT(date,SYSUTCDATETIME())
                        OR message.status='processing' AND message.lease_until>=SYSUTCDATETIME())),
                   company.daily_email_limit,
                   (SELECT COUNT(*) FROM lead_management.campaign_messages company_message
                    WHERE company_message.company_id=mailbox.company_id
                      AND (company_message.status='sent' AND company_message.sent_at>=CONVERT(date,SYSUTCDATETIME())
                        OR company_message.status='processing' AND company_message.lease_until>=SYSUTCDATETIME()))
            FROM app_config.mailpool_mailboxes mailbox
            JOIN auth.companies company ON company.id=mailbox.company_id
            WHERE mailbox.id=@mailboxId AND mailbox.company_id=@companyId;
            """;
        var id = Guid.NewGuid();
        var smtpUsername = request.UseImapCredentials ? null : request.SmtpUsername!.Trim();
        var smtpPassword = request.UseImapCredentials ? null : request.SmtpPassword!;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@id", id);
        command.Parameters.AddWithValue("@reconnectMailboxId", (object?)request.MailboxId ?? DBNull.Value);
        AddCompany(command);
        command.Parameters.AddWithValue("@email", request.EmailAddress.Trim().ToLowerInvariant());
        command.Parameters.AddWithValue("@senderName", request.SenderName.Trim());
        command.Parameters.AddWithValue("@imapHost", request.ImapHost.Trim().ToLowerInvariant());
        command.Parameters.AddWithValue("@imapPort", request.ImapPort);
        command.Parameters.AddWithValue("@imapSecurity", request.ImapSecurity);
        command.Parameters.AddWithValue("@imapUsername", request.ImapUsername.Trim());
        command.Parameters.AddWithValue("@imapPassword", credentialProtector.Protect(request.ImapPassword));
        command.Parameters.AddWithValue("@smtpHost", request.SmtpHost.Trim().ToLowerInvariant());
        command.Parameters.AddWithValue("@smtpPort", request.SmtpPort);
        command.Parameters.AddWithValue("@smtpSecurity", request.SmtpSecurity);
        command.Parameters.AddWithValue("@useImapCredentials", request.UseImapCredentials);
        command.Parameters.AddWithValue("@smtpUsername", (object?)smtpUsername ?? DBNull.Value);
        command.Parameters.AddWithValue(
            "@smtpPassword",
            smtpPassword is null ? DBNull.Value : credentialProtector.Protect(smtpPassword));
        command.Parameters.AddWithValue("@createdBy", createdBy);
        command.Parameters.AddWithValue("@dailySendingLimit", request.DailySendingLimit);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
            throw new InvalidOperationException("SQL Server did not return the connected mailbox.");
        return Read(reader);
    }

    public async Task<bool> UpdateAsync(
        Guid id,
        UpdateConnectedMailboxRequest request,
        CancellationToken cancellationToken)
    {
        const string sql = """
            IF NOT EXISTS(
                SELECT 1 FROM app_config.mailpool_mailboxes
                WHERE id=@id AND company_id=@companyId AND status<>'removed')
            BEGIN SELECT CAST(0 AS bit); RETURN; END;
            IF @status='disabled' AND EXISTS(
                SELECT 1
                FROM lead_management.campaign_mailboxes selected
                JOIN lead_management.campaigns campaign
                  ON campaign.company_id=selected.company_id AND campaign.id=selected.campaign_id
                WHERE selected.company_id=@companyId AND selected.mailbox_id=@id
                  AND selected.is_active=1 AND campaign.status='running'
                  AND NOT EXISTS(
                    SELECT 1
                    FROM lead_management.campaign_mailboxes alternative
                    JOIN app_config.mailpool_mailboxes mailbox
                      ON mailbox.company_id=alternative.company_id AND mailbox.id=alternative.mailbox_id
                     AND mailbox.status='connected'
                    WHERE alternative.company_id=selected.company_id
                      AND alternative.campaign_id=selected.campaign_id
                      AND alternative.is_active=1 AND alternative.mailbox_id<>@id))
                THROW 51020,'Pause or stop the affected campaign before disabling its last usable mailbox.',1;
            UPDATE app_config.mailpool_mailboxes
            SET daily_sending_limit=@limit,status=@status,updated_at=SYSUTCDATETIME()
            WHERE id=@id AND company_id=@companyId;
            SELECT CAST(1 AS bit);
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@id", id);
        AddCompany(command);
        command.Parameters.AddWithValue("@limit", request.DailySendingLimit);
        command.Parameters.AddWithValue("@status", request.Status);
        return (bool)(await command.ExecuteScalarAsync(cancellationToken) ?? false);
    }
    public async Task<bool> DeleteAsync(Guid id, CancellationToken cancellationToken)
    {
        const string sql =
            "DELETE app_config.mailpool_mailboxes WHERE id=@id AND company_id=@companyId;";
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@id", id);
        AddCompany(command);
        return await command.ExecuteNonQueryAsync(cancellationToken) == 1;
    }

    public async Task<MailboxConnectionSettings?> GetConnectionSettingsAsync(
        Guid id,
        CancellationToken cancellationToken)
        => await GetConnectionSettingsAsync(
            tenantAccessor.RequireCurrent().CompanyId, id, cancellationToken);

    public async Task<MailboxConnectionSettings?> GetConnectionSettingsAsync(
        Guid companyId,
        Guid id,
        CancellationToken cancellationToken)
    {
        const string sql="""
            SELECT id,email_address,sender_name,imap_host,imap_port,imap_security,
                   imap_username,imap_password_encrypted,smtp_host,smtp_port,smtp_security,
                   use_imap_credentials,smtp_username,smtp_password_encrypted
            FROM app_config.mailpool_mailboxes
            WHERE id=@id AND company_id=@companyId AND status='connected';
            """;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@id", id);
        command.Parameters.AddWithValue("@companyId", companyId);

        Guid mailboxId;
        string emailAddress, senderName, imapHost, imapSecurity, imapUsername;
        string smtpHost, smtpSecurity, smtpUsername, encryptedImapPassword;
        string? encryptedSmtpPassword;
        int imapPort, smtpPort;
        bool shared;
        await using (var reader = await command.ExecuteReaderAsync(cancellationToken))
        {
            if (!await reader.ReadAsync(cancellationToken)) return null;
            mailboxId = reader.GetGuid(0);
            emailAddress = reader.GetString(1);
            senderName = reader.GetString(2);
            imapHost = reader.GetString(3);
            imapPort = reader.GetInt32(4);
            imapSecurity = reader.GetString(5);
            imapUsername = reader.GetString(6);
            encryptedImapPassword = reader.GetString(7);
            smtpHost = reader.GetString(8);
            smtpPort = reader.GetInt32(9);
            smtpSecurity = reader.GetString(10);
            shared = reader.GetBoolean(11);
            smtpUsername = shared ? imapUsername : reader.GetString(12);
            encryptedSmtpPassword = shared ? null : reader.GetString(13);
        }

        var imapPassword = credentialProtector.Unprotect(encryptedImapPassword);
        var smtpPassword = shared
            ? imapPassword
            : credentialProtector.Unprotect(encryptedSmtpPassword!);

        if (credentialProtector.NeedsRotation(encryptedImapPassword)
            || encryptedSmtpPassword is not null
                && credentialProtector.NeedsRotation(encryptedSmtpPassword))
        {
            const string rotateSql = """
                UPDATE app_config.mailpool_mailboxes
                SET imap_password_encrypted=@imapPassword,
                    smtp_password_encrypted=@smtpPassword,
                    updated_at=SYSUTCDATETIME()
                WHERE id=@id AND company_id=@companyId;
                """;
            await using var rotate = new SqlCommand(rotateSql, connection);
            rotate.Parameters.AddWithValue("@id", mailboxId);
            rotate.Parameters.AddWithValue("@companyId", companyId);
            rotate.Parameters.AddWithValue("@imapPassword", credentialProtector.Protect(imapPassword));
            rotate.Parameters.AddWithValue(
                "@smtpPassword",
                shared ? DBNull.Value : credentialProtector.Protect(smtpPassword));
            await rotate.ExecuteNonQueryAsync(cancellationToken);
        }

        return new(
            mailboxId, emailAddress, senderName, imapHost, imapPort, imapSecurity,
            imapUsername, imapPassword, smtpHost, smtpPort, smtpSecurity,
            smtpUsername, smtpPassword);
    }

    public async Task<MailboxConnectionSettings?> GetDefaultConnectionSettingsAsync(
        CancellationToken cancellationToken)
    {
        const string sql = "SELECT TOP (1) id FROM app_config.mailpool_mailboxes WHERE company_id=@companyId AND status='connected' ORDER BY created_at,id;";
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        AddCompany(command);
        var id = await command.ExecuteScalarAsync(cancellationToken);
        return id is Guid mailboxId
            ? await GetConnectionSettingsAsync(mailboxId, cancellationToken)
            : null;
    }

    private void AddCompany(SqlCommand command) => command.Parameters.AddWithValue(
        "@companyId", tenantAccessor.RequireCurrent().CompanyId);

    private static ConnectedMailboxResponse Read(SqlDataReader reader)
    {
        var status = reader.GetString(13);
        return new(
            reader.GetGuid(0), reader.GetGuid(1), "imap_smtp", reader.GetString(2), reader.GetString(3),
            reader.GetString(4), reader.GetInt32(5), reader.GetString(6), reader.GetString(7),
            reader.GetString(8), reader.GetInt32(9), reader.GetString(10), reader.GetBoolean(11),
            reader.IsDBNull(12) ? null : reader.GetString(12), status,
            status == "connected" ? "unchecked" : "disconnected",
            reader.GetFieldValue<DateTimeOffset>(14), reader.GetFieldValue<DateTimeOffset>(15),
            reader.GetInt32(16), reader.GetInt32(17), reader.GetInt32(18), reader.GetInt32(19));
    }
}
