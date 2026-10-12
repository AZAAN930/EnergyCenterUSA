import { CommonModule } from '@angular/common';
import { A11yModule } from '@angular/cdk/a11y';
import { AfterViewChecked, Component, ElementRef, OnDestroy, OnInit, ViewChild, ViewEncapsulation, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MailboxMessage, MailboxMessageSummary } from '../../mailboxes.service';
import { ApiProspect, ProspectsService } from '../../prospects.service';
import { TabComponentBase } from '../tab-component-base';
import { EcButtonDirective } from '../../shared/ui/button';

@Component({
  selector: 'app-inbox-tab',
  imports: [A11yModule, CommonModule, FormsModule, EcButtonDirective],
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
  protected readonly leadSnapshot = signal<ApiProspect | null>(null);
  protected readonly leadSnapshotLoading = signal(false);
  protected readonly leadSnapshotError = signal('');
  private restoreFocus?: HTMLElement;
  private leadSnapshotRequestId = 0;
  protected readonly displayInboxMessages = computed<MailboxMessageSummary[]>(() =>
    this.inboxMessages() as MailboxMessageSummary[],
  );
  protected readonly connectedInboxMailboxes = computed(() =>
    this.mailboxes().filter((mailbox: { status: string }) => mailbox.status === 'connected'),
  );
  protected readonly unreadDisplayCount = computed(() =>
    this.displayInboxMessages().filter((message) => !message.isRead).length,
  );
  protected readonly activeInboxMessage = computed<MailboxMessage | null>(() => this.selectedInboxMessage());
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

  protected closeMessage(): void {
    this.leadSnapshotRequestId++;
    this.source.selectedInboxMessage.set(null);
    this.leadSnapshot.set(null);
    this.leadSnapshotLoading.set(false);
    this.leadSnapshotError.set('');
  }

  protected async openConversation(message: MailboxMessageSummary): Promise<void> {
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
    if (!message || !body || this.composeSending()) return;
    this.source.composeTo.set(this.senderEmail(message.from));
    this.source.composeSubject.set(message.subject.toLowerCase().startsWith('re:') ? message.subject : `Re: ${message.subject}`);
    this.source.composeBody.set(body);
    this.source.composeReplyToId.set(message.id);
    this.source.composeMailboxId.set(message.mailboxId || this.selectedInboxMailboxId());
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
