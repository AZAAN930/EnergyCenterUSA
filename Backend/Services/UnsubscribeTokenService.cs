using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.AspNetCore.DataProtection;

namespace Backend.Services;

public sealed class UnsubscribeTokenService(IDataProtectionProvider provider)
{
    private readonly IDataProtector protector=provider.CreateProtector("ECUSA.Unsubscribe.Target.v1");

    public string ForCampaignMessage(long messageId)=>Protect(new("campaign",messageId,null,null));
    public string ForEmail(Guid companyId,string email)=>Protect(new("email",null,companyId,email.Trim().ToLowerInvariant()));

    public bool TryRead(string? value,out UnsubscribeToken target)
    {
        target=default!;
        if(string.IsNullOrWhiteSpace(value)||value.Length>4096)return false;
        try
        {
            target=JsonSerializer.Deserialize<UnsubscribeToken>(protector.Unprotect(value))!;
            return target is { Kind:"campaign",MessageId:not null }
                or { Kind:"email",CompanyId:not null,Email:not null };
        }
        catch(Exception exception) when(exception is CryptographicException or JsonException){return false;}
    }

    private string Protect(UnsubscribeToken target)=>protector.Protect(JsonSerializer.Serialize(target));
}

public sealed record UnsubscribeToken(string Kind,long? MessageId,Guid? CompanyId,string? Email);
