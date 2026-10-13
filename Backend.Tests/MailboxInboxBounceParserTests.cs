using Backend.Services;
using MimeKit;

namespace Backend.Tests;

public sealed class MailboxInboxBounceParserTests
{
    [Fact]
    public void ExtractFailedRecipient_ReadsGmailAddressNotFoundBody()
    {
        var message=new MimeMessage
        {
            Subject="Delivery Status Notification (Failure)",
            Body=new TextPart("plain")
            {
                Text="Your message wasn't delivered to franchescahr@aeienergyservices.com because the address couldn't be found."
            }
        };

        Assert.Equal("franchescahr@aeienergyservices.com",MailboxInboxService.ExtractFailedRecipient(message));
    }

    [Fact]
    public void ExtractFailedRecipient_PrefersDeliveryStatusHeader()
    {
        var message=new MimeMessage();
        message.Headers.Add("X-Failed-Recipients","Recipient@Example.com");

        Assert.Equal("recipient@example.com",MailboxInboxService.ExtractFailedRecipient(message));
    }

    [Fact]
    public void ExtractFailedRecipient_ReadsPostfixFailureBody()
    {
        var message=new MimeMessage
        {
            Subject="Undelivered Mail Returned to Sender",
            Body=new TextPart("plain")
            {
                Text="This is the mail system at host smtp02.cbsolt.net.\n\n<missing@energy.test>: host mx.energy.test said: 550 5.1.1 User unknown"
            }
        };

        Assert.Equal("missing@energy.test",MailboxInboxService.ExtractFailedRecipient(message));
    }

    [Fact]
    public void ExtractFailedRecipient_ReadsDeliveryStatusMimePart()
    {
        var raw="""
            From: Mail Delivery System <mailer-daemon@smtp02.cbsolt.net>
            Subject: Undelivered Mail Returned to Sender
            MIME-Version: 1.0
            Content-Type: multipart/report; report-type=delivery-status; boundary=report

            --report
            Content-Type: text/plain

            Delivery failed.
            --report
            Content-Type: message/delivery-status

            Reporting-MTA: dns; smtp02.cbsolt.net

            Final-Recipient: rfc822; failed-recipient@energy.test
            Action: failed
            Status: 5.1.1
            --report--
            """;
        using var stream=new MemoryStream(System.Text.Encoding.UTF8.GetBytes(raw));
        var message=MimeMessage.Load(stream);

        Assert.Equal("failed-recipient@energy.test",MailboxInboxService.ExtractFailedRecipient(message));
    }
}
