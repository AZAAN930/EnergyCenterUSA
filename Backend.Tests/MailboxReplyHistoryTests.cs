using Backend.Services;
using MimeKit;

namespace Backend.Tests;

public sealed class MailboxReplyHistoryTests
{
    [Fact]
    public void MatchesDirectReplyFromConnectedMailbox()
    {
        var reply=Reply("OWNER@example.com","incoming@example.net");
        Assert.True(MailboxInboxService.IsReplyTo(reply,"incoming@example.net","owner@example.com"));
    }

    [Fact]
    public void MatchesLaterReplyReferencingOriginalMessage()
    {
        var reply=Reply("owner@example.com","later@example.net");
        reply.References.Add("incoming@example.net");
        Assert.True(MailboxInboxService.IsReplyTo(reply,"incoming@example.net","owner@example.com"));
    }

    [Theory]
    [InlineData("other@example.com","incoming@example.net")]
    [InlineData("owner@example.com","different@example.net")]
    [InlineData("owner@example.com","prefix-incoming@example.net")]
    public void ExcludesOtherSendersAndUnrelatedMessages(string sender,string parent)
    {
        Assert.False(MailboxInboxService.IsReplyTo(Reply(sender,parent),"incoming@example.net","owner@example.com"));
    }

    private static MimeMessage Reply(string sender,string parent)
    {
        var message=new MimeMessage { InReplyTo=parent };
        message.From.Add(MailboxAddress.Parse(sender));
        return message;
    }
}
