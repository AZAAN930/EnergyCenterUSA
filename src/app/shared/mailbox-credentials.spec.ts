import { parseMailboxCredentials } from './mailbox-credentials';

describe('parseMailboxCredentials', () => {
  it('parses the vertically copied SMTP and IMAP block and keeps separate passwords', () => {
    const result = parseMailboxCredentials(`
      **SMTP** **IMAP**
      Host
      smtp.mailpool.io
      Host
      imap.mailpool.io
      Port
      465
      Port
      993
      Username
      azaan@getscalecarepros.com
      Username
      azaan@getscalecarepros.com
      Password
      XYX
      Password
      XYZ
      TLS
      true
      TLS
      true
    `);

    expect(result.ok).toBeTrue();
    if (!result.ok) return;
    expect(result.credentials).toEqual(jasmine.objectContaining({
      emailAddress: 'azaan@getscalecarepros.com',
      smtpHost: 'smtp.mailpool.io',
      smtpPort: 465,
      smtpSecurity: 'ssl_tls',
      smtpPassword: 'XYX',
      imapHost: 'imap.mailpool.io',
      imapPort: 993,
      imapSecurity: 'ssl_tls',
      imapPassword: 'XYZ',
      useImapCredentials: false,
    }));
  });

  it('parses a two-column clipboard table', () => {
    const result = parseMailboxCredentials([
      'SMTP\tIMAP',
      'Host\tHost',
      'smtp.example.com\timap.example.com',
      'Port\tPort',
      '587\t143',
      'Username\tUsername',
      'sender@example.com\tsender@example.com',
      'Password\tPassword',
      'same-secret\tsame-secret',
      'TLS\tTLS',
      'true\ttrue',
    ].join('\n'));

    expect(result.ok).toBeTrue();
    if (!result.ok) return;
    expect(result.credentials.smtpSecurity).toBe('starttls');
    expect(result.credentials.imapSecurity).toBe('starttls');
    expect(result.credentials.useImapCredentials).toBeTrue();
  });

  it('reports missing values without exposing pasted secrets', () => {
    const result = parseMailboxCredentials('SMTP IMAP\nHost\nsmtp.example.com');
    expect(result.ok).toBeFalse();
    if (result.ok) return;
    expect(result.message).toContain('SMTP port');
    expect(result.message).not.toContain('smtp.example.com');
  });

  it('rejects connections that explicitly disable TLS', () => {
    const result = parseMailboxCredentials(`
      SMTP
      Host: smtp.example.com
      Port: 465
      Username: sender@example.com
      Password: smtp-secret
      TLS: false
      IMAP
      Host: imap.example.com
      Port: 993
      Username: sender@example.com
      Password: imap-secret
      TLS: true
    `);
    expect(result).toEqual({ ok: false, message: 'TLS must be enabled for both SMTP and IMAP connections.' });
  });
});
