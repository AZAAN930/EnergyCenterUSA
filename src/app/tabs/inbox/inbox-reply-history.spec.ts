import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ProspectsService } from '../../prospects.service';
import { CampaignsService } from '../../campaigns.service';
import { InboxTab } from './inbox';
import { MailboxMessage, ConnectedMailboxesService } from '../../mailboxes.service';
import { App } from '../../app';

describe('Inbox reply history', () => {
  beforeEach(() => TestBed.configureTestingModule({ providers: [
    { provide: ProspectsService, useValue: {} },
    { provide: CampaignsService, useValue: {} },
    { provide: ConnectedMailboxesService, useValue: {} },
  ] }));

  const createTab = () => TestBed.runInInjectionContext(() => new InboxTab()) as any;
  const message = (mailboxId = 'mailbox-a'): MailboxMessage => ({
    id: 42, mailboxId, from: 'lead@example.com', to: ['owner@example.com'], cc: [],
    subject: 'Re: Hello', body: 'Interested', htmlBody: null,
    receivedAt: '2026-11-13T09:00:00Z', isRead: true, hasAttachments: false,
    isDeliveryFailure: false, failedRecipient: null, failureReason: null, isPermanentFailure: false,
    replies: [{ messageId: 'sent@example.com', body: 'Here are the details', sentAt: '2026-11-13T09:05:00Z' }],
  });

  it('shows server-loaded replies in a fresh component after refresh', () => {
    expect(createTab().repliesFor(message())).toEqual(message().replies);
    expect(createTab().repliesFor(JSON.parse(JSON.stringify(message())))).toEqual(message().replies);
  });

  it('does not reuse replies for the same UID in another mailbox', () => {
    const tab = createTab();
    tab.repliesFor(message());
    expect(tab.repliesFor({ ...message('mailbox-b'), replies: [] })).toEqual([]);
  });

  it('retains the draft when sending fails', async () => {
    const tab = createTab();
    const error = signal('');
    tab.app = {
      selectedInboxMessage: signal(message()), composeSending: signal(false), inboxError: error,
      composeTo: signal(''), composeSubject: signal(''), composeBody: signal(''),
      composeReplyToId: signal(null), composeMailboxId: signal(''),
      sendInboxMessage: async () => error.set('SMTP unavailable'),
    };
    tab.replyDraft.set('My unsent reply');
    await tab.sendInlineReply();
    expect(tab.replyDraft()).toBe('My unsent reply');
    expect(tab.repliesFor(message())).toEqual(message().replies);
  });

  it('retains the draft when delivery is uncertain even if a refresh clears the error',async()=>{
    const tab=createTab();
    tab.app={selectedInboxMessage:signal(message()),composeSending:signal(false),inboxError:signal(''),
      composeTo:signal(''),composeSubject:signal(''),composeBody:signal(''),composeReplyToId:signal(null),composeMailboxId:signal(''),
      sendInboxMessage:async()=>false};
    tab.replyDraft.set('Do not resend automatically');
    await tab.sendInlineReply();
    expect(tab.replyDraft()).toBe('Do not resend automatically');
    expect(tab.sessionNotice()).toBe('');
  });

  it('adds a successful send to the selected conversation for both reply composers', async () => {
    const context = sendContext();
    await (App.prototype as any).sendInboxMessage.call(context);
    expect(context.selectedInboxMessage()?.replies?.map((reply) => reply.body))
      .toEqual(['Here are the details', 'New reply']);
  });

  it('does not add a reply to another mailbox with the same UID during a send', async () => {
    const context = sendContext();
    context.mailboxesApi.sendMessage = async () => {
      context.selectedInboxMessage.set(message('mailbox-b'));
    };
    await (App.prototype as any).sendInboxMessage.call(context);
    expect(context.selectedInboxMessage()?.replies).toEqual(message().replies);
  });

  const sendContext = () => ({
    composeMailboxId: signal('mailbox-a'), selectedInboxMailboxId: signal('mailbox-a'),
    composeSending: signal(false), inboxError: signal(''), composeOpen: signal(false),
    composeTo: signal('lead@example.com'), composeSubject: signal('Re: Hello'),
    composeBody: signal('New reply'), composeReplyToId: signal(42),
    selectedInboxMessage: signal<MailboxMessage | null>(message()),
    mailboxesApi: { databaseEnabled:signal(false),sendMessage: async () => {}, rememberMessage: () => {} }, showToast: () => {},
  });
});
