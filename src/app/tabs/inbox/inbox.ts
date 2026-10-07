import { CommonModule } from '@angular/common';
import { A11yModule } from '@angular/cdk/a11y';
import { AfterViewChecked, Component, ElementRef, OnDestroy, OnInit, ViewChild, ViewEncapsulation, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MailboxMessage, MailboxMessageSummary } from '../../mailboxes.service';
import { ApiProspect, ProspectsService } from '../../prospects.service';
import { TabComponentBase } from '../tab-component-base';

const PREVIEW_MESSAGES: MailboxMessageSummary[] = [
  { id: -1, from: 'Ahad Arain <ahadarain771@gmail.com>', subject: 'Re: Quick question about your energy goals', preview: 'Tuesday works for me. Let’s do 10 AM CT.', receivedAt: '2026-10-07T11:28:00-05:00', isRead: true, hasAttachments: false },
  { id: -2, from: 'Sarah Mitchell <sarah@greengrid.example>', subject: 'Re: Solar efficiency assessment', preview: 'Could you share the case study you mentioned?', receivedAt: '2026-10-07T10:14:00-05:00', isRead: false, hasAttachments: false },
  { id: -3, from: 'James Carter <james@pinecrest.example>', subject: 'Re: Reducing peak energy costs', preview: 'This looks interesting. I would like to learn more.', receivedAt: '2026-10-07T09:42:00-05:00', isRead: true, hasAttachments: false },
  { id: -4, from: 'David Kim <david@apexsolar.example>', subject: 'Re: Energy planning for Apex Solar', preview: 'We are not reviewing new partners this quarter.', receivedAt: '2026-10-06T16:06:00-05:00', isRead: true, hasAttachments: false },
  { id: -5, from: 'Emily Rogers <emily@recharge.example>', subject: 'Re: Commercial energy consultation', preview: 'Thanks for the information. Can you send pricing?', receivedAt: '2026-10-06T13:35:00-05:00', isRead: false, hasAttachments: true },
];

const PREVIEW_DETAILS: Record<number, MailboxMessage> = {
  [-1]: { ...PREVIEW_MESSAGES[0], to: ['azaan@energycenterusa.com'], cc: [], body: `Tuesday works for me. Let’s do 10 AM CT.\n\nOn Mon, Oct 6, 2026 at 5:12 PM Azaan Adams wrote:\nHi Ahad,\n\nGreat to hear from you. I’d be happy to jump on a quick call and share how we help businesses reduce operating costs with practical energy solutions.\n\nWould Tuesday or Wednesday work for you this week?`, htmlBody: null },
  [-2]: { ...PREVIEW_MESSAGES[1], to: ['azaan@energycenterusa.com'], cc: [], body: `Hi Azaan,\n\nCould you share the case study you mentioned, particularly the results for multi-site operators?\n\nThanks,\nSarah\n\nOn Tue, Oct 7, 2026 at 9:05 AM Azaan Adams wrote:\nHi Sarah,\n\nWe recently helped a regional operator identify avoidable peak-demand costs across six locations. I can send the short case study if that would be useful.`, htmlBody: null },
  [-3]: { ...PREVIEW_MESSAGES[2], to: ['azaan@energycenterusa.com'], cc: [], body: 'This looks interesting. I would like to learn more about the assessment and what you need from our facilities team.', htmlBody: null },
  [-4]: { ...PREVIEW_MESSAGES[3], to: ['azaan@energycenterusa.com'], cc: [], body: 'Thanks for reaching out. We are not reviewing new partners this quarter, but you can check back early next year.', htmlBody: null },
  [-5]: { ...PREVIEW_MESSAGES[4], to: ['azaan@energycenterusa.com'], cc: ['operations@recharge.example'], body: `Thanks for the information. Can you send pricing for an initial assessment of three commercial locations?\n\nOn Mon, Oct 6, 2026 at 2:18 PM Azaan Adams wrote:\nHi Emily,\n\nOur team helps operators find practical savings before committing to major equipment changes. The first step is a focused energy assessment.`, htmlBody: null },
};

@Component({
  selector: 'app-inbox-tab',
  imports: [A11yModule, CommonModule, FormsModule],
  templateUrl: './inbox.html',
  styleUrl: './inbox.scss',
  encapsulation: ViewEncapsulation.None,
})
export class InboxTab extends TabComponentBase implements AfterViewChecked, OnDestroy, OnInit {
  private readonly prospectsApi = inject(ProspectsService);
  @ViewChild('composeDialog') private composeDialog?: ElementRef<HTMLElement>;
  protected readonly inboxSearch = signal('');
  protected readonly inboxView = signal<'all' | 'unread'>('all');
  protected readonly replyDraft = signal('');
  protected readonly sessionNotice = signal('');
  protected readonly sessionReplies = signal<Record<number, string[]>>({});
  protected readonly selectedPreviewMessage = signal<MailboxMessage | null>(PREVIEW_DETAILS[-1]);
  protected readonly leadSnapshot = signal<ApiProspect | null>(null);
  protected readonly leadSnapshotLoading = signal(false);
  protected readonly leadSnapshotError = signal('');
  private restoreFocus?: HTMLElement;
  private leadSnapshotRequestId = 0;
  protected readonly displayInboxMessages = computed<MailboxMessageSummary[]>(() => {
    const messages = this.inboxMessages() as MailboxMessageSummary[];
    return messages.length ? messages : PREVIEW_MESSAGES;
  });
  protected readonly unreadDisplayCount = computed(() =>
    this.displayInboxMessages().filter((message) => !message.isRead).length,
  );
  protected readonly activeInboxMessage = computed<MailboxMessage | null>(() =>
    (this.inboxMessages() as MailboxMessageSummary[]).length ? this.selectedInboxMessage() : this.selectedPreviewMessage(),
  );
  protected readonly filteredInboxMessages = computed(() => {
    const query = this.inboxSearch().trim().toLowerCase();
    return this.displayInboxMessages().filter(
      (message) =>
        (this.inboxView() === 'all' || !message.isRead) &&
        (!query || `${message.from} ${message.subject} ${message.preview}`.toLowerCase().includes(query)),
    );
  });
  protected readonly activeMailboxEmail = computed(() =>
    this.mailboxes().find((mailbox: { id: string; emailAddress: string }) => mailbox.id === this.selectedInboxMailboxId())?.emailAddress ?? '',
  );
  protected readonly displayMailboxEmail = computed(() => this.activeMailboxEmail() || 'azaan@energycenterusa.com');

  protected closeMessage(): void {
    this.leadSnapshotRequestId++;
    this.source.selectedInboxMessage.set(null);
    this.selectedPreviewMessage.set(null);
    this.leadSnapshot.set(null);
    this.leadSnapshotLoading.set(false);
    this.leadSnapshotError.set('');
  }

  protected async openConversation(message: MailboxMessageSummary): Promise<void> {
    if (message.id < 0) {
      const preview = PREVIEW_DETAILS[message.id];
      this.selectedPreviewMessage.set(preview);
      await this.loadLeadSnapshot(preview);
      return;
    }
    this.selectedPreviewMessage.set(null);
    await this.source.openInboxMessage(message);
    const opened = this.source.selectedInboxMessage() as MailboxMessage | null;
    if (opened?.id === message.id) await this.loadLeadSnapshot(opened);
  }

  protected initials(value: string): string {
    const name = value.replace(/<[^>]+>/g, '').replace(/["']/g, '').trim();
    const parts = name.split(/\s+/).filter(Boolean);
    return (parts.length > 1 ? `${parts[0][0]}${parts[1][0]}` : name.slice(0, 2)).toUpperCase();
  }

  protected senderName(value: string): string {
    return value.replace(/<[^>]+>/g, '').replace(/["']/g, '').trim() || value;
  }

  protected senderEmail(value: string): string {
    return value.match(/<([^>]+)>/)?.[1] ?? value.match(/[\w.+-]+@[\w.-]+/)?.[0] ?? value;
  }

  protected websiteLabel(value: string): string {
    try {
      return new URL(value).hostname.replace(/^www\./, '');
    } catch {
      return value;
    }
  }

  protected currentMessageText(body: string): string {
    return this.splitMessageBody(body).current;
  }

  protected quotedMessageText(body: string): string {
    return this.splitMessageBody(body).quoted;
  }

  protected repliesFor(messageId: number): string[] {
    return this.sessionReplies()[messageId] || [];
  }

  private splitMessageBody(body: string): { current: string; quoted: string } {
    const normalized = body.replace(/\r\n/g, '\n').trim();
    const separator = normalized.search(/\nOn [\s\S]{0,220}?wrote:\s*\n/i);
    if (separator < 0) return { current: normalized, quoted: '' };
    const quotedStart = normalized.indexOf('\n', separator + 1);
    return {
      current: normalized.slice(0, separator).trim(),
      quoted: normalized.slice(quotedStart + 1).replace(/^>\s?/gm, '').trim(),
    };
  }

  protected showSessionNotice(message: string): void {
    this.sessionNotice.set(message);
    window.setTimeout(() => this.sessionNotice() === message && this.sessionNotice.set(''), 3200);
  }

  private async loadLeadSnapshot(message: MailboxMessage): Promise<void> {
    const email = this.senderEmail(message.from).trim().toLowerCase();
    const requestId = ++this.leadSnapshotRequestId;
    this.leadSnapshot.set(null);
    this.leadSnapshotError.set('');
    this.leadSnapshotLoading.set(true);
    try {
      const page = await this.prospectsApi.getPage(1, 1, {
        searchField: 'email',
        search: email,
        ownerUserId: this.source.selectedOwnerUserId?.() || undefined,
      });
      if (requestId !== this.leadSnapshotRequestId) return;
      this.leadSnapshot.set(
        page.items.find((lead) => lead.email?.trim().toLowerCase() === email) ?? null,
      );
    } catch {
      if (requestId === this.leadSnapshotRequestId)
        this.leadSnapshotError.set('Lead details could not be loaded.');
    } finally {
      if (requestId === this.leadSnapshotRequestId) this.leadSnapshotLoading.set(false);
    }
  }

  protected async sendInlineReply(): Promise<void> {
    const message = this.activeInboxMessage();
    const body = this.replyDraft().trim();
    if (!message || message.id < 0 || !body || this.composeSending()) return;
    this.source.composeTo.set(this.senderEmail(message.from));
    this.source.composeSubject.set(message.subject.toLowerCase().startsWith('re:') ? message.subject : `Re: ${message.subject}`);
    this.source.composeBody.set(body);
    this.source.composeReplyToId.set(message.id);
    await this.source.sendInboxMessage();
    if (!this.inboxError()) {
      this.sessionReplies.update((items) => ({ ...items, [message.id]: [...(items[message.id] ?? []), body] }));
      this.replyDraft.set('');
      this.showSessionNotice('Reply sent through your connected mailbox.');
    }
  }

  protected dismissComposeBackdrop(event: MouseEvent): void {
    if (event.target === event.currentTarget) this.source.closeCompose();
  }

  ngOnInit(): void {
    const message = this.activeInboxMessage();
    if (message) void this.loadLeadSnapshot(message);
  }

  ngAfterViewChecked(): void {
    const dialog = this.composeDialog?.nativeElement;
    if (dialog && !this.restoreFocus) {
      this.restoreFocus = document.activeElement instanceof HTMLElement ? document.activeElement : undefined;
      queueMicrotask(() => dialog.querySelector<HTMLElement>('[data-compose-initial]')?.focus());
    } else if (!dialog && this.restoreFocus) {
      this.restoreFocus.focus();
      this.restoreFocus = undefined;
    }
  }

  ngOnDestroy(): void {
    this.restoreFocus?.focus();
  }
}
