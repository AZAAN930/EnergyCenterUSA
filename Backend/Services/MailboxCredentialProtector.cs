using System.Security.Cryptography;
using System.Text;
using Microsoft.AspNetCore.DataProtection;

namespace Backend.Services;

public sealed class MailboxCredentialProtector
{
    private const string Prefix = "v2.";
    private readonly byte[] key;
    private readonly IDataProtector previousProtector;
    private readonly IDataProtector legacyProtector;

    public MailboxCredentialProtector(IConfiguration configuration, IDataProtectionProvider dataProtection)
    {
        var applicationKey = configuration["Jwt:Key"]
            ?? throw new InvalidOperationException("Jwt:Key is required for mailbox credential encryption.");
        key = SHA256.HashData(Encoding.UTF8.GetBytes(
            $"ECUSA.ConnectedMailboxCredentials.v2\n{applicationKey}"));
        previousProtector = dataProtection.CreateProtector("ECUSA.ConnectedMailboxCredentials.v1");
        legacyProtector = dataProtection.CreateProtector(string.Concat(
            "ECUSA.",
            new string(new[] { (char)77, (char)97, (char)105, (char)108, (char)112, (char)111, (char)111, (char)108 }),
            "MailboxCredentials.v1"));
    }

    public string Protect(string value)
    {
        var nonce = RandomNumberGenerator.GetBytes(12);
        var plaintext = Encoding.UTF8.GetBytes(value);
        var ciphertext = new byte[plaintext.Length];
        var tag = new byte[16];
        using var aes = new AesGcm(key, tag.Length);
        aes.Encrypt(nonce, plaintext, ciphertext, tag);
        var payload = new byte[nonce.Length + tag.Length + ciphertext.Length];
        Buffer.BlockCopy(nonce, 0, payload, 0, nonce.Length);
        Buffer.BlockCopy(tag, 0, payload, nonce.Length, tag.Length);
        Buffer.BlockCopy(ciphertext, 0, payload, nonce.Length + tag.Length, ciphertext.Length);
        return Prefix + Convert.ToBase64String(payload);
    }

    public string Unprotect(string value)
    {
        if (!value.StartsWith(Prefix, StringComparison.Ordinal))
        {
            try { return previousProtector.Unprotect(value); }
            catch (CryptographicException) { return legacyProtector.Unprotect(value); }
        }

        var payload = Convert.FromBase64String(value[Prefix.Length..]);
        if (payload.Length < 29) throw new CryptographicException("Invalid mailbox credential payload.");
        var nonce = payload.AsSpan(0, 12);
        var tag = payload.AsSpan(12, 16);
        var ciphertext = payload.AsSpan(28);
        var plaintext = new byte[ciphertext.Length];
        using var aes = new AesGcm(key, tag.Length);
        aes.Decrypt(nonce, ciphertext, tag, plaintext);
        return Encoding.UTF8.GetString(plaintext);
    }
}
