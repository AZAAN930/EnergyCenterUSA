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
}