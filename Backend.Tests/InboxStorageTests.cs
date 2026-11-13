using Backend.Contracts;
using Backend.Data;
using Backend.Services;
using MimeKit;

namespace Backend.Tests;

public sealed class InboxStorageTests
{
    [Fact]
    public void Thread_identity_follows_reference_headers_instead_of_subject()
    {
        var root=Content("root@example.test",null,[]);
        var reply=Content("reply@example.test","root@example.test",["root@example.test"]);
        var later=Content("later@example.test","reply@example.test",["root@example.test","reply@example.test"]);
        Assert.Equal(InboxRepository.ThreadKey(root),InboxRepository.ThreadKey(reply));
        Assert.Equal(InboxRepository.ThreadKey(root),InboxRepository.ThreadKey(later));
        Assert.NotEqual(InboxRepository.ThreadKey(root),InboxRepository.ThreadKey(Content("unrelated@example.test",null,[])));
    }

    [Fact]
    public void Import_preserves_bounce_metadata_and_email_thread_headers()
    {
        var message=new MimeMessage { MessageId="bounce@example.test",InReplyTo="sent@example.test",
            Subject="Delivery Status Notification (Failure)",Body=new TextPart("plain")
            {Text="Your message wasn't delivered to missing@example.com because the address couldn't be found."} };
        message.From.Add(MailboxAddress.Parse("mailer-daemon@example.test"));
        message.References.Add("sent@example.test");
        var content=InboxSyncWorker.Content(message);
        Assert.True(content.IsDeliveryFailure);
        Assert.Equal("missing@example.com",content.FailedRecipient);
        Assert.Equal("Address not found",content.FailureReason);
        Assert.Equal("sent@example.test",content.InReplyTo);
        Assert.Contains("sent@example.test",content.References);
    }

    private static InboxEmailContent Content(string id,string? parent,string[] references)=>
        new(id,parent,references,"lead@example.test",[],[],"Same subject","Body",null,"Body",false,false,null,null,false);
}
