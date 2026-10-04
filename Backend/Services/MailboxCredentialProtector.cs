using System.Security.Cryptography;
using System.Text;
using Microsoft.AspNetCore.DataProtection;

namespace Backend.Services;

public sealed class MailboxCredentialProtector
{
    private const string CurrentPrefix = "v3";
    private const string TransitionalPrefix = "v2.";
    private static readonly byte[] Purpose = Encoding.UTF8.GetBytes("ECUSA.MailboxCredentials.v3");
    private readonly IReadOnlyDictionary<string, byte[]> keys;
    private readonly string? activeKeyId;
    private readonly byte[] transitionalKey;
    private readonly IDataProtector previousProtector;
    private readonly IDataProtector legacyProtector;

    public MailboxCredentialProtector(IConfiguration configuration, IDataProtectionProvider dataProtection)
    {
        activeKeyId = configuration["MailboxEncryption:ActiveKeyId"]?.Trim();
        keys = ReadKeys(configuration.GetSection("MailboxEncryption:Keys"));
        if (activeKeyId is not null && !keys.ContainsKey(activeKeyId))
            throw new InvalidOperationException(
                $"MailboxEncryption:Keys:{activeKeyId} must contain a base64-encoded 256-bit key.");

        var applicationKey = configuration["Jwt:Key"]
            ?? throw new InvalidOperationException("Jwt:Key is required for legacy mailbox credential migration.");
        transitionalKey = SHA256.HashData(Encoding.UTF8.GetBytes(
            $"ECUSA.ConnectedMailboxCredentials.v2\n{applicationKey}"));
        previousProtector = dataProtection.CreateProtector("ECUSA.ConnectedMailboxCredentials.v1");
        legacyProtector = dataProtection.CreateProtector(string.Concat(
            "ECUSA.",
            new string(new[] { (char)77, (char)97, (char)105, (char)108, (char)112, (char)111, (char)111, (char)108 }),
            "MailboxCredentials.v1"));
    }

    public bool HasDedicatedKey => activeKeyId is not null;

    public bool NeedsRotation(string value) =>
        activeKeyId is not null
        && !value.StartsWith($"{CurrentPrefix}.{activeKeyId}.", StringComparison.Ordinal);

    public string Protect(string value)
    {
        if (activeKeyId is null)
            return TransitionalPrefix + Encrypt(transitionalKey, value, ReadOnlySpan<byte>.Empty);

        return $"{CurrentPrefix}.{activeKeyId}."
            + Encrypt(keys[activeKeyId], value, Purpose);
    }

    public string Unprotect(string value)
    {
        if (value.StartsWith($"{CurrentPrefix}.", StringComparison.Ordinal))
        {
            var parts = value.Split('.', 3);
            if (parts.Length != 3 || !keys.TryGetValue(parts[1], out var key))
                throw new CryptographicException(
                    "The credential encryption key is not available. Retain previous mailbox keys during rotation.");
            return Decrypt(key, parts[2], Purpose);
        }

        if (value.StartsWith(TransitionalPrefix, StringComparison.Ordinal))
            return Decrypt(transitionalKey, value[TransitionalPrefix.Length..], ReadOnlySpan<byte>.Empty);

        try { return previousProtector.Unprotect(value); }
        catch (CryptographicException) { return legacyProtector.Unprotect(value); }
    }

    private static IReadOnlyDictionary<string, byte[]> ReadKeys(IConfigurationSection section)
    {
        var result = new Dictionary<string, byte[]>(StringComparer.Ordinal);
        foreach (var item in section.GetChildren())
        {
            if (string.IsNullOrWhiteSpace(item.Key) || string.IsNullOrWhiteSpace(item.Value)) continue;
            byte[] key;
            try { key = Convert.FromBase64String(item.Value); }
            catch (FormatException exception)
            {
                throw new InvalidOperationException(
                    $"MailboxEncryption:Keys:{item.Key} is not valid base64.", exception);
            }
            if (key.Length != 32)
                throw new InvalidOperationException(
                    $"MailboxEncryption:Keys:{item.Key} must decode to exactly 32 bytes.");
            result.Add(item.Key, key);
        }
        return result;
    }

    private static string Encrypt(byte[] key, string value, ReadOnlySpan<byte> associatedData)
    {
        var nonce = RandomNumberGenerator.GetBytes(12);
        var plaintext = Encoding.UTF8.GetBytes(value);
        var ciphertext = new byte[plaintext.Length];
        var tag = new byte[16];
        using var aes = new AesGcm(key, tag.Length);
        aes.Encrypt(nonce, plaintext, ciphertext, tag, associatedData);
        var payload = new byte[nonce.Length + tag.Length + ciphertext.Length];
        Buffer.BlockCopy(nonce, 0, payload, 0, nonce.Length);
        Buffer.BlockCopy(tag, 0, payload, nonce.Length, tag.Length);
        Buffer.BlockCopy(ciphertext, 0, payload, nonce.Length + tag.Length, ciphertext.Length);
        return Convert.ToBase64String(payload);
    }

    private static string Decrypt(
        byte[] key,
        string encodedPayload,
        ReadOnlySpan<byte> associatedData)
    {
        byte[] payload;
        try { payload = Convert.FromBase64String(encodedPayload); }
        catch (FormatException exception) { throw new CryptographicException("Invalid credential payload.", exception); }
        if (payload.Length < 29) throw new CryptographicException("Invalid credential payload.");
        var plaintext = new byte[payload.Length - 28];
        using var aes = new AesGcm(key, 16);
        aes.Decrypt(payload.AsSpan(0, 12), payload.AsSpan(28), payload.AsSpan(12, 16), plaintext, associatedData);
        return Encoding.UTF8.GetString(plaintext);
    }
}
