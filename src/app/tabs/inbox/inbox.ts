import { CommonModule } from '@angular/common';
import { A11yModule } from '@angular/cdk/a11y';
import { AfterViewChecked, Component, ElementRef, OnDestroy, OnInit, ViewChild, ViewEncapsulation, computed, effect, inject, isDevMode, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { SelectModule } from 'primeng/select';
import { MailboxMessage, MailboxMessageSummary } from '../../mailboxes.service';
import { ApiProspect, ProspectsService } from '../../prospects.service';
import { CampaignDraft, CampaignRecipientStatus, CampaignsService, CampaignSummary } from '../../campaigns.service';
import { TabComponentBase } from '../tab-component-base';
import { EcButtonDirective } from '../../shared/ui/button';
import { formatInboxMessage } from './inbox-message-formatting';

@Component({
  selector: 'app-inbox-tab',
  imports: [A11yModule, CommonModule, FormsModule, SelectModule, EcButtonDirective],
  templateUrl: './inbox.html',
  styleUrl: './inbox.scss',
  encapsulation: ViewEncapsulation.None,
})
export class InboxTab extends TabComponentBase implements AfterViewChecked, OnDestroy, OnInit {
  private readonly demoLead: ApiProspect | null = isDevMode() ? {
    id: 1001, displayId: 'PR-1001', name: 'Hassan', type: 'General freight',
    phone: '(312) 555-0148', email: 'hassan@example.com', address: '825 W Fulton Market, Chicago, IL',
    website: 'https://example.com', zipcode: '60607', status: 'Replied',
    createdAt: '2026-09-28T14:20:00Z', updatedAt: '2026-10-20T22:37:00Z',
    emailSubject: null, emailBody: null,
  } : null;
  private readonly demoMessage: (MailboxMessage & MailboxMessageSummary) | null = isDevMode() ? {
    id: 0,
    mailboxId: 'local-demo',
    mailboxEmail: 'ahad@getscalecarepros.com',
    from: 'Hassan <hassan@example.com>',
    to: ['ahad@getscalecarepros.com'],
    cc: [],
    subject: 'Re: Hassan, quick question about PODs',
    preview: 'sure',
    body: 'sure\n\nOn Tue, Oct 20, 2026 wrote:\n> Hi Hassan,\n> When a truck delivers at Hassan, does the paperwork reach billing right away, or does someone still have to chase down PODs and BOLs?\n> We put together a free *Load-to-Cash Guide* showing how to organize load documents, catch missing paperwork, and spot potential detention charges.\n> Get the Free Guide →',
    htmlBody: '<p>sure</p><div>On Tue, Oct 20, 2026 wrote:</div><blockquote><p>Hi Hassan,</p><p>When a truck delivers at Hassan, does the paperwork reach billing right away, or does someone still have to chase down PODs and BOLs?</p><p>We put together a <strong>free Load-to-Cash Guide</strong> showing how to organize load documents, catch missing paperwork, and spot potential detention charges.</p><p><a href="https://example.com/load-to-cash"><strong>Get the Free Guide →</strong></a></p></blockquote>',
    receivedAt: '2026-10-20T22:37:00-04:00',
    isRead: true,
    hasAttachments: false,
    isDeliveryFailure: false,
    failedRecipient: null,
    failureReason: null,
    isPermanentFailure: false,
  } : null;
  private readonly selectedDemoMessage = signal<MailboxMessage | null>(null);
  private readonly prospectsApi = inject(ProspectsService);
  private readonly campaignsApi = inject(CampaignsService);
  @ViewChild('composeDialog') private composeDialog?: ElementRef<HTMLElement>;
  protected readonly inboxSearch = signal('');
  protected readonly inboxView = signal<'all' | 'unread'>('all');
  protected readonly replyDraft = signal('');
  protected readonly sessionNotice = signal('');
  protected readonly sessionReplies = signal<Record<number, string[]>>({});
  protected readonly leadSnapshot = signal<ApiProspect | null>(null);
  protected readonly leadSnapshotLoading = signal(false);
  protected readonly leadSnapshotError = signal('');
  protected readonly leadCampaigns = signal<LeadCampaignActivity[]>([]);
  protected readonly leadCampaignsLoading = signal(false);
  protected readonly leadCampaignsError = signal('');
  protected readonly bounceLeads = signal<Record<string, ApiProspect | null>>({});
  private restoreFocus?: HTMLElement;
  private leadSnapshotRequestId = 0;
  private readonly campaignDetailsCache = new Map<number, CampaignDraft>();
  protected readonly displayInboxMessages = computed<MailboxMessageSummary[]>(() => {
    const messages = this.inboxMessages() as MailboxMessageSummary[];
    return this.demoMessage ? [this.demoMessage, ...messages] : messages;
  });
  protected readonly connectedInboxMailboxes = computed(() =>
    this.mailboxes().filter((mailbox: { status: string }) => mailbox.status === 'connected'),
  );
  protected readonly inboxMailboxOptions = computed(() => {
    const mailboxes = this.connectedInboxMailboxes() as { id: string; emailAddress: string }[];
    return [
      ...(mailboxes.length > 1 ? [{ label: 'All mailboxes', value: 'all' }] : []),
      ...mailboxes.map((mailbox) => ({ label: mailbox.emailAddress, value: mailbox.id })),
    ];
  });
  protected readonly unreadDisplayCount = computed(() =>
    this.displayInboxMessages().filter((message) => !message.isRead).length,
  );
  protected readonly activeInboxMessage = computed<MailboxMessage | null>(
    () => this.selectedDemoMessage() ?? this.selectedInboxMessage(),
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
    this.activeInboxMessage()?.mailboxEmail
      ?? this.mailboxes().find((mailbox: { id: string; emailAddress: string }) => mailbox.id === this.selectedInboxMailboxId())?.emailAddress
      ?? '',
  );
  protected readonly displayMailboxEmail = computed(() => this.activeMailboxEmail() || 'mailbox@pulse.local');
  private readonly syncBounceLeadLookups = effect(() => {
    for (const message of this.displayInboxMessages()) {
      const email = message.failedRecipient?.trim().toLowerCase();
      if (message.isDeliveryFailure && email && !(email in this.bounceLeads())) void this.loadBounceLead(email);
    }
  });

  protected closeMessage(): void {
    this.leadSnapshotRequestId++;
    this.selectedDemoMessage.set(null);
    this.source.selectedInboxMessage.set(null);
    this.leadSnapshot.set(null);
    this.leadSnapshotLoading.set(false);
    this.leadSnapshotError.set('');
    this.leadCampaigns.set([]);
    this.leadCampaignsLoading.set(false);
    this.leadCampaignsError.set('');
  }

  protected async openConversation(message: MailboxMessageSummary): Promise<void> {
    if (message.id === this.demoMessage?.id && message.mailboxId === this.demoMessage.mailboxId) {
      this.source.selectedInboxMessage.set(null);
      this.selectedDemoMessage.set(this.demoMessage);
      this.leadSnapshot.set(this.demoLead);
      this.leadSnapshotLoading.set(false);
      this.leadSnapshotError.set('');
      this.leadCampaigns.set([demoCampaignActivity]);
      this.leadCampaignsLoading.set(false);
      this.leadCampaignsError.set('');
      return;
    }
    this.selectedDemoMessage.set(null);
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

  protected currentMessageHtml(message: MailboxMessage): string {
    return formatInboxMessage(message.body, message.htmlBody).currentHtml;
  }

  protected bounceLead(message: MailboxMessageSummary | MailboxMessage): ApiProspect | null {
    return message.failedRecipient ? this.bounceLeads()[message.failedRecipient.toLowerCase()] ?? null : null;
  }

  protected messageContactName(message: MailboxMessageSummary | MailboxMessage): string {
    return message.isDeliveryFailure
      ? this.bounceLead(message)?.name || message.failedRecipient || 'Unknown recipient'
      : this.senderName(message.from);
  }

  protected messageContactEmail(message: MailboxMessageSummary | MailboxMessage): string {
    return message.isDeliveryFailure ? message.failedRecipient || 'Recipient unavailable' : this.senderEmail(message.from);
  }

  protected deliveryFailureTitle(message: MailboxMessageSummary | MailboxMessage): string {
    return message.failureReason || 'Delivery failed';
  }

  protected quotedMessageHtml(message: MailboxMessage): string {
    return formatInboxMessage(message.body, message.htmlBody).quotedHtml;
  }

  protected repliesFor(message: MailboxMessage): { body: string; sentAt: string | null }[] {
    if (message.mailboxId === this.demoMessage?.mailboxId)
      return (this.sessionReplies()[message.id] || []).map((body) => ({ body, sentAt: null }));
    return message.replies ?? [];
  }

  protected showSessionNotice(message: string): void {
    this.sessionNotice.set(message);
    window.setTimeout(() => this.sessionNotice() === message && this.sessionNotice.set(''), 3200);
  }

  private async loadLeadSnapshot(message: MailboxMessage): Promise<void> {
    const email = (message.isDeliveryFailure ? message.failedRecipient : this.senderEmail(message.from))?.trim().toLowerCase() || '';
    const requestId = ++this.leadSnapshotRequestId;
    this.leadSnapshot.set(null);
    this.leadSnapshotError.set('');
    this.leadSnapshotLoading.set(true);
    this.leadCampaigns.set([]);
    this.leadCampaignsError.set('');
    try {
      const page = await this.prospectsApi.getPage(1, 1, {
        searchField: 'email',
        search: email,
        ownerUserId: this.source.selectedOwnerUserId?.() || undefined,
      });
      if (requestId !== this.leadSnapshotRequestId) return;
      const lead = page.items.find((item) => item.email?.trim().toLowerCase() === email) ?? null;
      this.leadSnapshot.set(lead);
      if (lead) void this.loadLeadCampaigns(lead, requestId);
      else this.leadCampaigns.set([]);
    } catch {
      if (requestId === this.leadSnapshotRequestId)
        this.leadSnapshotError.set('Lead details could not be loaded.');
    } finally {
      if (requestId === this.leadSnapshotRequestId) this.leadSnapshotLoading.set(false);
    }
  }

  private async loadBounceLead(email: string): Promise<void> {
    this.bounceLeads.update((items) => ({ ...items, [email]: null }));
    try {
      const page = await this.prospectsApi.getPage(1, 1, {
        searchField: 'email', search: email,
        ownerUserId: this.source.selectedOwnerUserId?.() || undefined,
      });
      const lead = page.items.find((item) => item.email?.trim().toLowerCase() === email) ?? null;
      this.bounceLeads.update((items) => ({ ...items, [email]: lead }));
    } catch { /* The inbox still shows the failed address when lead lookup is unavailable. */ }
  }

  private async loadLeadCampaigns(lead: ApiProspect, requestId: number): Promise<void> {
    this.leadCampaigns.set([]);
    this.leadCampaignsError.set('');
    this.leadCampaignsLoading.set(true);
    try {
      const summaries = await this.campaignsApi.list();
      const details = await Promise.all(summaries.map(async (summary) => {
        const cached = this.campaignDetailsCache.get(summary.id);
        if (cached) return { summary, details: cached };
        const campaign = await this.campaignsApi.get(summary.id);
        this.campaignDetailsCache.set(summary.id, campaign);
        return { summary, details: campaign };
      }));
      if (requestId !== this.leadSnapshotRequestId) return;
      this.leadCampaigns.set(details.flatMap(({ summary, details: campaign }) => {
        const recipient = campaign.recipientStatuses?.find((item) => item.prospect.id === lead.id);
        return recipient ? [campaignActivity(summary, recipient)] : [];
      }).sort((left, right) => Date.parse(right.lastSentAt ?? right.statusAt) - Date.parse(left.lastSentAt ?? left.statusAt)));
    } catch {
      if (requestId === this.leadSnapshotRequestId)
        this.leadCampaignsError.set('Campaign activity could not be loaded.');
    } finally {
      if (requestId === this.leadSnapshotRequestId) this.leadCampaignsLoading.set(false);
    }
  }

  protected async sendInlineReply(): Promise<void> {
    const message = this.activeInboxMessage();
    const body = this.replyDraft().trim();
    if (!message || !body || this.composeSending()) return;
    if (message.id === this.demoMessage?.id && message.mailboxId === this.demoMessage.mailboxId) {
      this.sessionReplies.update((items) => ({ ...items, [message.id]: [...(items[message.id] ?? []), body] }));
      this.replyDraft.set('');
      this.showSessionNotice('Demo reply added locally.');
      return;
    }
    this.source.composeTo.set(this.senderEmail(message.from));
    this.source.composeSubject.set(message.subject.toLowerCase().startsWith('re:') ? message.subject : `Re: ${message.subject}`);
    this.source.composeBody.set(body);
    this.source.composeReplyToId.set(message.id);
    this.source.composeMailboxId.set(message.mailboxId || this.selectedInboxMailboxId());
    await this.source.sendInboxMessage();
    if (!this.inboxError()) {
      this.replyDraft.set('');
      this.showSessionNotice('Reply sent through your connected mailbox.');
    }
  }

  protected dismissComposeBackdrop(event: MouseEvent): void {
    if (event.target === event.currentTarget) this.source.closeCompose();
  }

  ngOnInit(): void {
    if (this.demoMessage) {
      this.selectedDemoMessage.set(this.demoMessage);
      this.leadSnapshot.set(this.demoLead);
      this.leadCampaigns.set([demoCampaignActivity]);
      return;
    }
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

interface LeadCampaignActivity {
  id: number;
  name: string;
  campaignStatus: string;
  enrollmentStatus: string;
  currentStep: number;
  messageCount: number;
  sentCount: number;
  lastSentAt: string | null;
  openCount: number;
  clickCount: number;
  statusAt: string;
  mailboxEmail: string;
}

function campaignActivity(summary: CampaignSummary, recipient: CampaignRecipientStatus): LeadCampaignActivity {
  return {
    id: summary.id, name: summary.name, campaignStatus: summary.status,
    enrollmentStatus: recipient.enrollmentStatus, currentStep: recipient.currentStep,
    messageCount: recipient.messageCount, sentCount: recipient.sentCount,
    lastSentAt: recipient.lastSentAt, openCount: recipient.openCount,
    clickCount: recipient.clickCount, statusAt: recipient.statusAt,
    mailboxEmail: recipient.mailboxEmail,
  };
}

const demoCampaignActivity: LeadCampaignActivity = {
  id: 101, name: 'Load-to-Cash Outreach', campaignStatus: 'running',
  enrollmentStatus: 'replied', currentStep: 1, messageCount: 1, sentCount: 1,
  lastSentAt: '2026-10-20T14:10:00Z', openCount: 2, clickCount: 1,
  statusAt: '2026-10-20T22:37:00Z', mailboxEmail: 'ahad@getscalecarepros.com',
};
