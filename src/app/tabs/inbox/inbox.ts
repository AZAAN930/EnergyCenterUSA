import { CommonModule } from '@angular/common';
import { A11yModule } from '@angular/cdk/a11y';
import { AfterViewChecked, Component, ElementRef, OnDestroy, ViewChild, ViewEncapsulation, computed, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { SelectModule } from 'primeng/select';
import { MailboxMessageSummary } from '../../mailboxes.service';
import { TabComponentBase } from '../tab-component-base';

@Component({
  selector: 'app-inbox-tab',
  imports: [A11yModule, CommonModule, FormsModule, SelectModule],
  templateUrl: './inbox.html',
  styleUrl: './inbox.scss',
  encapsulation: ViewEncapsulation.None,
})
export class InboxTab extends TabComponentBase implements AfterViewChecked, OnDestroy {
  @ViewChild('composeDialog') private composeDialog?: ElementRef<HTMLElement>;
  protected readonly inboxSearch = signal('');
  protected readonly inboxFilter = signal<'all' | 'interested' | 'needs-reply' | 'not-interested'>('all');
  protected readonly replyMode = signal<'reply' | 'reply-all' | 'forward'>('reply');
  protected readonly replyDraft = signal('');
  protected readonly sessionNotice = signal('');
  protected readonly sessionStatuses = signal<Record<number, 'Interested' | 'Needs reply' | 'Not interested'>>({});
  protected readonly qualifiedMessages = signal<Record<number, boolean>>({});
  protected readonly leadAddedMessages = signal<Record<number, boolean>>({});
  protected readonly bookedMessages = signal<Record<number, boolean>>({});
  protected readonly sessionReplies = signal<Record<number, string[]>>({});
  private restoreFocus?: HTMLElement;
  protected readonly filteredInboxMessages = computed(() => {
    const query = this.inboxSearch().trim().toLowerCase();
    const messages = this.inboxMessages() as MailboxMessageSummary[];
    return messages.filter((message) => {
      const matchesSearch = !query || `${message.from} ${message.subject} ${message.preview}`.toLowerCase().includes(query);
      const status = this.messageStatus(message);
      const filter = this.inboxFilter();
      return matchesSearch && (filter === 'all' || status.toLowerCase().replaceAll(' ', '-') === filter);
    });
  });
  protected readonly activeMailboxEmail = computed(() =>
    this.mailboxes().find((mailbox: { id: string; emailAddress: string }) => mailbox.id === this.selectedInboxMailboxId())?.emailAddress ?? '',
  );

  protected closeMessage(): void {
    this.source.selectedInboxMessage.set(null);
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

  protected messageStatus(message: MailboxMessageSummary | { id: number; isRead: boolean }): 'Interested' | 'Needs reply' | 'Not interested' {
    return this.sessionStatuses()[message.id] ?? (message.isRead ? 'Interested' : 'Needs reply');
  }

  protected filterCount(filter: 'all' | 'interested' | 'needs-reply' | 'not-interested'): number {
    const messages = this.inboxMessages() as MailboxMessageSummary[];
    return filter === 'all' ? messages.length : messages.filter((message) => this.messageStatus(message).toLowerCase().replaceAll(' ', '-') === filter).length;
  }

  protected setMessageStatus(id: number, status: 'Interested' | 'Needs reply' | 'Not interested'): void {
    this.sessionStatuses.update((items) => ({ ...items, [id]: status }));
    this.showSessionNotice(`Status changed to ${status} for this session.`);
  }

  protected toggleSessionFlag(kind: 'qualified' | 'lead' | 'booked', id: number): void {
    const store = kind === 'qualified' ? this.qualifiedMessages : kind === 'lead' ? this.leadAddedMessages : this.bookedMessages;
    store.update((items) => ({ ...items, [id]: !items[id] }));
    const labels = { qualified: 'Qualification', lead: 'Lead selection', booked: 'Call booking' };
    this.showSessionNotice(`${labels[kind]} updated for this session.`);
  }

  protected showSessionNotice(message: string): void {
    this.sessionNotice.set(message);
    window.setTimeout(() => this.sessionNotice() === message && this.sessionNotice.set(''), 3200);
  }

  protected async sendInlineReply(): Promise<void> {
    const message = this.selectedInboxMessage();
    const body = this.replyDraft().trim();
    if (!message || !body || this.composeSending()) return;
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
