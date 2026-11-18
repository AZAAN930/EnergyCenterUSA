using System.Net.Mail;
using System.Text.RegularExpressions;
using Backend.Contracts;
using Backend.Data;

namespace Backend.Services;

public static partial class WebsiteLeadValidation
{
    [GeneratedRegex("^[a-z0-9]+(?:-[a-z0-9]+)*$")]
    private static partial Regex ResourceCode();
    public static bool Code(string? value)=>value is {Length:>0 and <=100} && ResourceCode().IsMatch(value);
    public static bool HttpsUrl(string? value,bool originOnly=false)
    {
        if(value is not {Length:>0 and <=2048}||!Uri.TryCreate(value,UriKind.Absolute,out var url)||url.Scheme!="https"||url.UserInfo.Length!=0)return false;
        return !originOnly || value.Length<=512 && url.AbsolutePath=="/" && url.Query.Length==0 && url.Fragment.Length==0 && value==url.GetLeftPart(UriPartial.Authority);
    }
    public static bool Email(string? value)
    {
        if(value is not {Length:>0 and <=254}||value.Any(char.IsControl)||!MailAddress.TryCreate(value.Trim(),out var parsed)||!parsed.Address.Equals(value.Trim(),StringComparison.OrdinalIgnoreCase)||!parsed.Host.Contains('.'))return false;
        try{return ProspectEmailNormalizer.Normalize(value) is not null;}catch(FormatException){return false;}
    }
    public static bool Intake(WebsiteIntakeRequest r)=>Email(r.Email)&&Code(r.Resource)&&r.RequestId!=Guid.Empty &&
        (r.Source is null || r.Source.Count<=3 && r.Source.All(x=>x.Key is "utm_source" or "utm_medium" or "utm_campaign" && x.Value is {Length:<=100} && !x.Value.Any(char.IsControl)));
}
