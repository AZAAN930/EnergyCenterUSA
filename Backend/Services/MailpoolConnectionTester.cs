using Backend.Contracts;
using MailKit.Net.Imap;
using MailKit.Net.Smtp;
using MailKit.Security;

namespace Backend.Services;

public sealed class MailpoolConnectionTester
{
    public async Task TestAsync(
        MailpoolConnectionSettings settings,
        CancellationToken cancellationToken)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(TimeSpan.FromSeconds(30));

        using (var imap = new ImapClient())
        {
            await imap.ConnectAsync(
                settings.ImapHost,
                settings.ImapPort,
                Security(settings.ImapSecurity),
                timeout.Token);
            await imap.AuthenticateAsync(
                settings.ImapUsername,
                settings.ImapPassword,
                timeout.Token);
            await imap.DisconnectAsync(true, timeout.Token);
        }

        using var smtp = new SmtpClient();
        await smtp.ConnectAsync(
            settings.SmtpHost,
            settings.SmtpPort,
            Security(settings.SmtpSecurity),
            timeout.Token);
        await smtp.AuthenticateAsync(
            settings.SmtpUsername,
            settings.SmtpPassword,
            timeout.Token);
        await smtp.DisconnectAsync(true, timeout.Token);
    }

    private static SecureSocketOptions Security(string value) => value switch
    {
        "ssl_tls" => SecureSocketOptions.SslOnConnect,
        "starttls" => SecureSocketOptions.StartTls,
        _ => throw new ArgumentOutOfRangeException(nameof(value))
    };
}
