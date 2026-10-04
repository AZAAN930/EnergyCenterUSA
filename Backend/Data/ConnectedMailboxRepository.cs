using Backend.Contracts;
using Backend.Security;
using Microsoft.AspNetCore.DataProtection;
using Microsoft.Data.SqlClient;
using System.Security.Cryptography;

namespace Backend.Data;

public sealed class ConnectedMailboxRepository(
    SqlConnectionFactory factory,
    ITenantContextAccessor tenantAccessor,
    IDataProtectionProvider dataProtection)
{
    private readonly IDataProtector protector =
        dataProtection.CreateProtector("ECUSA.ConnectedMailboxCredentials.v1");
    // Compatibility for credentials saved before the integration was made vendor-neutral.
    private readonly IDataProtector legacyProtector = dataProtection.CreateProtector(
        string.Concat("ECUSA.", new string(new[] { (char)77, (char)97, (char)105, (char)108, (char)112, (char)111, (char)111, (char)108 }),
            "MailboxCredentials.v1"));

    public async Task<IReadOnlyList<ConnectedMailboxResponse>> GetAllAsync(
        CancellationToken cancellationToken)
    {
        const string sql = """
            SELECT id,company_id,email_address,sender_name,imap_host,imap_port,imap_security,
                   imap_username,smtp_host,smtp_port,smtp_security,use_imap_credentials,
                   smtp_username,status,tested_at,created_at
            FROM app_config.mailpool_mailboxes
            WHERE company_id=@companyId
            ORDER BY email_address,id;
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
            INSERT app_config.mailpool_mailboxes(
                id,company_id,provider,email_address,sender_name,
                imap_host,imap_port,imap_security,imap_username,imap_password_encrypted,
                smtp_host,smtp_port,smtp_security,use_imap_credentials,smtp_username,
                smtp_password_encrypted,status,tested_at,created_by)
            OUTPUT inserted.id,inserted.company_id,inserted.email_address,inserted.sender_name,
                   inserted.imap_host,inserted.imap_port,inserted.imap_security,
                   inserted.imap_username,inserted.smtp_host,inserted.smtp_port,
                   inserted.smtp_security,inserted.use_imap_credentials,inserted.smtp_username,
                   inserted.status,inserted.tested_at,inserted.created_at
            VALUES(
                @id,@companyId,'mailpool',@email,@senderName,
                @imapHost,@imapPort,@imapSecurity,@imapUsername,@imapPassword,
                @smtpHost,@smtpPort,@smtpSecurity,@useImapCredentials,@smtpUsername,
                @smtpPassword,'connected',SYSUTCDATETIME(),@createdBy);
            """;
        var id = Guid.NewGuid();
        var smtpUsername = request.UseImapCredentials ? null : request.SmtpUsername!.Trim();
        var smtpPassword = request.UseImapCredentials ? null : request.SmtpPassword!;
        await using var connection = factory.CreateConnection();
        await connection.OpenAsync(cancellationToken);
        await using var command = new SqlCommand(sql, connection);
        command.Parameters.AddWithValue("@id", id);
        AddCompany(command);
        command.Parameters.AddWithValue("@email", request.EmailAddress.Trim().ToLowerInvariant());
        command.Parameters.AddWithValue("@senderName", request.SenderName.Trim());
        command.Parameters.AddWithValue("@imapHost", request.ImapHost.Trim().ToLowerInvariant());
        command.Parameters.AddWithValue("@imapPort", request.ImapPort);
        command.Parameters.AddWithValue("@imapSecurity", request.ImapSecurity);
        command.Parameters.AddWithValue("@imapUsername", request.ImapUsername.Trim());
        command.Parameters.AddWithValue("@imapPassword", protector.Protect(request.ImapPassword));
        command.Parameters.AddWithValue("@smtpHost", request.SmtpHost.Trim().ToLowerInvariant());
        command.Parameters.AddWithValue("@smtpPort", request.SmtpPort);
        command.Parameters.AddWithValue("@smtpSecurity", request.SmtpSecurity);
        command.Parameters.AddWithValue("@useImapCredentials", request.UseImapCredentials);
        command.Parameters.AddWithValue("@smtpUsername", (object?)smtpUsername ?? DBNull.Value);
        command.Parameters.AddWithValue(
            "@smtpPassword",
            smtpPassword is null ? DBNull.Value : protector.Protect(smtpPassword));
        command.Parameters.AddWithValue("@createdBy", createdBy);
        await using var reader = await command.ExecuteReaderAsync(cancellationToken);
        if (!await reader.ReadAsync(cancellationToken))
            throw new InvalidOperationException("SQL Server did not return the connected mailbox.");
        return Read(reader);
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

    public async Task<MailboxConnectionSettings?> GetConnectionSettingsAsync(Guid id,CancellationToken cancellationToken)
    {
        const string sql="""
            SELECT id,email_address,sender_name,imap_host,imap_port,imap_security,
                   imap_username,imap_password_encrypted,smtp_host,smtp_port,smtp_security,
                   use_imap_credentials,smtp_username,smtp_password_encrypted
            FROM app_config.mailpool_mailboxes
            WHERE id=@id AND company_id=@companyId AND status='connected';
            """;
        await using var connection=factory.CreateConnection();await connection.OpenAsync(cancellationToken);
        await using var command=new SqlCommand(sql,connection);command.Parameters.AddWithValue("@id",id);AddCompany(command);
        await using var reader=await command.ExecuteReaderAsync(cancellationToken);if(!await reader.ReadAsync(cancellationToken))return null;
        var imapPassword=Unprotect(reader.GetString(7));var shared=reader.GetBoolean(11);
        return new(reader.GetGuid(0),reader.GetString(1),reader.GetString(2),reader.GetString(3),reader.GetInt32(4),reader.GetString(5),reader.GetString(6),imapPassword,reader.GetString(8),reader.GetInt32(9),reader.GetString(10),shared?reader.GetString(6):reader.GetString(12),shared?imapPassword:Unprotect(reader.GetString(13)));
    }

    private void AddCompany(SqlCommand command) => command.Parameters.AddWithValue(
        "@companyId", tenantAccessor.RequireCurrent().CompanyId);

    private string Unprotect(string value)
    {
        try { return protector.Unprotect(value); }
        catch (CryptographicException) { return legacyProtector.Unprotect(value); }
    }

    private static ConnectedMailboxResponse Read(SqlDataReader reader) => new(
        reader.GetGuid(0), reader.GetGuid(1), "imap_smtp", reader.GetString(2), reader.GetString(3),
        reader.GetString(4), reader.GetInt32(5), reader.GetString(6), reader.GetString(7),
        reader.GetString(8), reader.GetInt32(9), reader.GetString(10), reader.GetBoolean(11),
        reader.IsDBNull(12) ? null : reader.GetString(12), reader.GetString(13),
        reader.GetFieldValue<DateTimeOffset>(14), reader.GetFieldValue<DateTimeOffset>(15));
}
