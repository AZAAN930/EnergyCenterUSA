using System.Net;

namespace Backend.Services;

public static class MailboxTestEmail
{
    public static string Html(string body,string? trackedUrl,string? linkLabel,Guid token,string baseUrl)
    {
        var root=baseUrl.TrimEnd('/');
        var content=WebUtility.HtmlEncode(body).Replace("\r\n","\n",StringComparison.Ordinal).Replace("\n","<br>",StringComparison.Ordinal);
        var link=string.IsNullOrWhiteSpace(trackedUrl)?string.Empty:$"<p style=\"margin:24px 0\"><a href=\"{root}/api/mailbox-test-tracking/click/{token:D}\">{WebUtility.HtmlEncode(string.IsNullOrWhiteSpace(linkLabel)?"Open test link":linkLabel)}</a></p>";
        return $"<p>{content}</p>{link}<p style=\"margin-top:24px;font-size:12px;color:#66736b\"><a href=\"{root}/api/mailbox-test-tracking/unsubscribe/{token:D}\">Unsubscribe from this test</a></p><img src=\"{root}/api/mailbox-test-tracking/open/{token:D}\" width=\"1\" height=\"1\" alt=\"\" style=\"display:none\" />";
    }
}
