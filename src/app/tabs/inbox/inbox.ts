import { CommonModule } from '@angular/common';
import { AfterViewChecked, Component, ElementRef, OnDestroy, ViewChild, ViewEncapsulation, computed, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MailboxMessageSummary } from '../../mailboxes.service';
import { TabComponentBase } from '../tab-component-base';

@Component({
  selector: 'app-inbox-tab',
  imports: [CommonModule, FormsModule],
  templateUrl: './inbox.html',
  styleUrl: './inbox.scss',
  encapsulation: ViewEncapsulation.None,
})
export class InboxTab extends TabComponentBase implements AfterViewChecked, OnDestroy {
  @ViewChild('composeDialog') private composeDialog?: ElementRef<HTMLDialogElement>;
  protected readonly inboxSearch = signal('');
  private restoreFocus?: HTMLElement;
  protected readonly filteredInboxMessages = computed(() => {
    const query = this.inboxSearch().trim().toLowerCase();
    const messages = this.inboxMessages() as MailboxMessageSummary[];
    return query
      ? messages.filter((message) => `${message.from} ${message.subject} ${message.preview}`.toLowerCase().includes(query))
      : messages;
  });
  protected readonly activeMailboxEmail = computed(() =>
    this.mailboxes().find((mailbox: { id: string; emailAddress: string }) => mailbox.id === this.selectedInboxMailboxId())?.emailAddress ?? '',
  );

  protected closeMessage(): void {
    this.source.selectedInboxMessage.set(null);
  }

  protected dismissComposeBackdrop(event: MouseEvent): void {
    if (event.target === event.currentTarget) this.source.closeCompose();
  }

  protected cancelCompose(event: Event): void {
    event.preventDefault();
    this.source.closeCompose();
  }

  ngAfterViewChecked(): void {
    const dialog = this.composeDialog?.nativeElement;
    if (dialog && !dialog.open) {
      this.restoreFocus = document.activeElement instanceof HTMLElement ? document.activeElement : undefined;
      dialog.showModal();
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
