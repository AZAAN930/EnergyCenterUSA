using Backend.Contracts;
using Backend.Data;
using Microsoft.Data.SqlClient;

namespace Backend.Tests;

public sealed class InboxSqlServerIntegrationTests
{
    [SqlServerFact]
    public async Task Import_reply_reconciliation_reset_and_tenant_isolation()
    {
        var connectionString=Environment.GetEnvironmentVariable(SqlServerFactAttribute.ConnectionStringEnvironmentVariable)!;
        await using var connection=new SqlConnection(connectionString);
        await connection.OpenAsync();
        await using(var guard=new SqlCommand("SELECT DB_NAME()",connection))
            Assert.Contains("test",(string)(await guard.ExecuteScalarAsync())!,StringComparison.OrdinalIgnoreCase);
        var companyId=Guid.NewGuid();var mailboxId=Guid.NewGuid();var userId=(Guid)(await new SqlCommand("SELECT TOP(1) id FROM auth.users",connection).ExecuteScalarAsync())!;
        var suffix=companyId.ToString("N");
        await using(var setup=new SqlCommand("""
            INSERT auth.companies(id,name,slug,status,created_by) VALUES(@company,'Inbox storage test',@suffix,'suspended',@user);
            INSERT app_config.mailpool_mailboxes(id,company_id,email_address,sender_name,imap_host,imap_port,imap_security,
                imap_username,imap_password_encrypted,smtp_host,smtp_port,smtp_security,use_imap_credentials,status,tested_at,created_by,daily_sending_limit)
            VALUES(@mailbox,@company,@email,'Test','imap.invalid',993,'ssl_tls',@email,'test','smtp.invalid',587,'starttls',1,'connected',SYSUTCDATETIME(),@user,100);
            """,connection))
        {
            setup.Parameters.AddWithValue("@company",companyId);setup.Parameters.AddWithValue("@mailbox",mailboxId);
            setup.Parameters.AddWithValue("@suffix",suffix);setup.Parameters.AddWithValue("@email",$"inbox-{suffix}@example.test");setup.Parameters.AddWithValue("@user",userId);
            await setup.ExecuteNonQueryAsync();
        }
        try
        {
            var repository=new InboxRepository(new(connectionString),new TestTenantContext(companyId,userId));
            var lease=Guid.NewGuid();
            Assert.True(await repository.AcquireAsync(companyId,mailboxId,lease,default));
            Assert.False(await repository.AcquireAsync(companyId,mailboxId,Guid.NewGuid(),default));
            await repository.PrepareFolderAsync(companyId,mailboxId,"inbox","INBOX",1,default);
            var content=new InboxEmailContent("incoming@example.test",null,[],"lead@example.test",["owner@example.test"],[],"Hello","Interested",null,"Interested",false,false,null,null,false);
            var received=new StoredInboxEmail(0,companyId,mailboxId,"inbox",1,10,content,DateTimeOffset.UtcNow,false,"received");
            await repository.StoreBatchAsync(companyId,mailboxId,"inbox",1,[received],10,10,true,lease,default);
            await repository.StoreBatchAsync(companyId,mailboxId,"inbox",1,[received],10,10,true,lease,default);
            await using(var ownerCheck=new SqlCommand("""
                SELECT COUNT(*) FROM sys.foreign_keys WHERE parent_object_id=OBJECT_ID('lead_management.realtime_events') AND name='FK_realtime_events_owner';
                SELECT COUNT(*) FROM lead_management.realtime_events WHERE company_id=@company AND event_type='InboxChanged';
                SELECT COUNT(*) FROM lead_management.realtime_events WHERE company_id=@company AND event_type='InboxChanged'
                    AND (owner_user_id<>@owner OR processed_at IS NULL);
                """,connection))
            {
                ownerCheck.Parameters.AddWithValue("@company",companyId);ownerCheck.Parameters.AddWithValue("@owner",userId);
                await using var ownerReader=await ownerCheck.ExecuteReaderAsync();
                Assert.True(await ownerReader.ReadAsync());Assert.Equal(1,ownerReader.GetInt32(0));
                Assert.True(await ownerReader.NextResultAsync());Assert.True(await ownerReader.ReadAsync());Assert.True(ownerReader.GetInt32(0)>0);
                Assert.True(await ownerReader.NextResultAsync());Assert.True(await ownerReader.ReadAsync());Assert.Equal(0,ownerReader.GetInt32(0));
            }
            var page=await repository.WorkspaceAsync(null,50,null,null,default);
            var incoming=Assert.Single(page.Items);
            Assert.Equal(10,page.Sync.Single(s=>s.Folder=="inbox").LastUid);
            Assert.Equal("Interested",incoming.Preview);
            var isolated=new InboxRepository(new(connectionString),new TestTenantContext(Guid.NewGuid()));
            Assert.Null(await isolated.FindAsync(mailboxId,incoming.Id,default));
            Assert.Empty((await isolated.WorkspaceAsync(null,50,null,null,default)).Items);
            Assert.NotNull(await repository.ConversationAsync(mailboxId,incoming.Id,default));
            Assert.Single(await repository.PendingReadsAsync(companyId,mailboxId,"inbox",1,default));
            await repository.ReconcileAsync(companyId,mailboxId,"inbox",1,[(10,false)],default);
            Assert.True((await repository.FindAsync(mailboxId,incoming.Id,default))!.IsRead);
            await repository.CompleteReadsAsync(companyId,mailboxId,[incoming.Id],default);

            var requestId=Guid.NewGuid();
            var reply=content with { MessageId="reply@example.test",InReplyTo=content.MessageId,References=[content.MessageId!],From="owner@example.test",Body="Details" };
            var created=await repository.CreateOutgoingAsync(mailboxId,requestId,incoming.Id,reply,default);
            Assert.True(created.Created);
            Assert.False((await repository.CreateOutgoingAsync(mailboxId,requestId,incoming.Id,reply,default)).Created);
            await repository.SetDeliveryAsync(created.Email,"sent",default);
            var conversation=await repository.ConversationAsync(mailboxId,incoming.Id,default);
            Assert.Equal(2,conversation!.ThreadMessages!.Count);
            Assert.Equal(created.Email.Id,conversation.ThreadMessages.Single(m=>m.IsOutgoing).Id);
            await repository.PrepareFolderAsync(companyId,mailboxId,"sent","Sent",1,default);
            await repository.StoreBatchAsync(companyId,mailboxId,"sent",1,
                [created.Email with { ProviderUid=7,UidValidity=1 }],7,7,true,lease,default);
            Assert.Empty(await repository.PendingSentCopiesAsync(companyId,mailboxId,default));
            Assert.Equal(created.Email.Id,(await repository.ConversationAsync(mailboxId,incoming.Id,default))!.ThreadMessages!.Single(m=>m.IsOutgoing).Id);

            await Assert.ThrowsAsync<SqlException>(()=>repository.StoreBatchAsync(companyId,mailboxId,"inbox",1,[],999,10,true,Guid.NewGuid(),default));
            Assert.Equal(10,(await repository.WorkspaceAsync(null,50,null,null,default)).Sync.Single(s=>s.Folder=="inbox").LastUid);
            var followup=content with { MessageId="followup@example.test",InReplyTo=reply.MessageId,References=[],Body="Follow-up" };
            var later=followup with { MessageId="later@example.test",InReplyTo=followup.MessageId,Body="Another follow-up" };
            await repository.StoreBatchAsync(companyId,mailboxId,"inbox",1,
                [received with { ProviderUid=11,Content=followup },received with { ProviderUid=12,Content=later }],12,10,true,lease,default);
            Assert.Equal(4,(await repository.ConversationAsync(mailboxId,incoming.Id,default))!.ThreadMessages!.Count);
            await repository.PrepareFolderAsync(companyId,mailboxId,"inbox","INBOX",2,default);
            Assert.Null(await repository.FindAsync(mailboxId,incoming.Id,default));
            await repository.StoreBatchAsync(companyId,mailboxId,"inbox",2,
                [received with { UidValidity=2,Content=content with { MessageId="new@example.test",Body="Different email, reused UID" } }],10,10,true,lease,default);
            var reset=Assert.Single((await repository.WorkspaceAsync(null,50,null,null,default)).Items);
            Assert.NotEqual(incoming.Id,reset.Id);
            await repository.ReconcileAsync(companyId,mailboxId,"inbox",2,[],default);
            Assert.Empty((await repository.WorkspaceAsync(null,50,null,null,default)).Items);
            await repository.StoreBatchAsync(companyId,mailboxId,"inbox",2,[received with { UidValidity=2 }],10,10,true,lease,default);
            await repository.PrepareFolderAsync(companyId,mailboxId,"inbox","INBOX",2,default,Enumerable.Repeat((byte)1,32).ToArray());
            Assert.Empty((await repository.WorkspaceAsync(null,50,null,null,default)).Items);
            await repository.ReleaseAsync(companyId,mailboxId,lease,false,default);
        }
        finally
        {
            await using var cleanup=new SqlCommand("""
                DELETE lead_management.realtime_events WHERE company_id=@company;
                DELETE lead_management.inbox_messages WHERE company_id=@company;
                DELETE lead_management.inbox_folder_sync WHERE company_id=@company;
                DELETE app_config.mailpool_mailboxes WHERE company_id=@company;
                DELETE auth.companies WHERE id=@company;
                """,connection);
            cleanup.Parameters.AddWithValue("@company",companyId);await cleanup.ExecuteNonQueryAsync();
        }
    }
}
