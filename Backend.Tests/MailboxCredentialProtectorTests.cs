using Backend.Services;
using Microsoft.AspNetCore.DataProtection;
using Microsoft.Extensions.Configuration;

namespace Backend.Tests;

public sealed class MailboxCredentialProtectorTests
{
    private static readonly string KeyOne = Convert.ToBase64String(Enumerable.Range(1, 32).Select(x => (byte)x).ToArray());
    private static readonly string KeyTwo = Convert.ToBase64String(Enumerable.Range(33, 32).Select(x => (byte)x).ToArray());

    [Fact]
    public void Dedicated_key_round_trips_credentials()
    {
        var protector = Create("2026-10", new Dictionary<string, string> { ["2026-10"] = KeyOne });
        var encrypted = protector.Protect("correct horse battery staple");

        Assert.StartsWith("v3.2026-10.", encrypted);
        Assert.Equal("correct horse battery staple", protector.Unprotect(encrypted));
        Assert.False(protector.NeedsRotation(encrypted));
    }

    [Fact]
    public void Retained_key_decrypts_and_marks_credentials_for_lazy_rotation()
    {
        var previous = Create("2026-10", new Dictionary<string, string> { ["2026-10"] = KeyOne });
        var encrypted = previous.Protect("secret");
        var current = Create("2027-04", new Dictionary<string, string>
        {
            ["2026-10"] = KeyOne,
            ["2027-04"] = KeyTwo
        });

        Assert.Equal("secret", current.Unprotect(encrypted));
        Assert.True(current.NeedsRotation(encrypted));
        Assert.StartsWith("v3.2027-04.", current.Protect("secret"));
    }

    private static MailboxCredentialProtector Create(
        string activeKeyId,
        IReadOnlyDictionary<string, string> keys)
    {
        var values = new Dictionary<string, string?>
        {
            ["Jwt:Key"] = "test-only-legacy-migration-key",
            ["MailboxEncryption:ActiveKeyId"] = activeKeyId
        };
        foreach (var (id, key) in keys) values[$"MailboxEncryption:Keys:{id}"] = key;
        var configuration = new ConfigurationBuilder().AddInMemoryCollection(values).Build();
        return new(configuration, new EphemeralDataProtectionProvider());
    }
}
