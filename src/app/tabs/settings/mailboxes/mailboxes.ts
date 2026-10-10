import { CommonModule } from '@angular/common';
import { Component, inject, signal, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConnectedMailbox, ConnectedMailboxesService, MailboxRequestError } from '../../../mailboxes.service';
import { TabComponentBase } from '../../tab-component-base';

@Component({
  selector: 'app-mailboxes-settings-tab',
  imports: [CommonModule, FormsModule],
  templateUrl: './mailboxes.html',
  styleUrl: './mailboxes.scss',
  encapsulation: ViewEncapsulation.None,
})
export class MailboxesSettingsTab extends TabComponentBase {
  private readonly mailboxesApi = inject(ConnectedMailboxesService);
  protected readonly editorOpen = signal(false);
  protected readonly saving = signal(false);
  protected readonly editingMailbox = signal<ConnectedMailbox | null>(null);
  protected readonly form = {
    emailAddress:'',senderName:'',imapHost:'',imapPort:993,imapSecurity:'ssl_tls' as 'ssl_tls'|'starttls',
    imapUsername:'',imapPassword:'',smtpHost:'',smtpPort:587,smtpSecurity:'starttls' as 'ssl_tls'|'starttls',
    useImapCredentials:true,smtpUsername:'',smtpPassword:'',dailySendingLimit:100,status:'connected' as 'connected'|'disabled',
  };

  protected canManageMailboxes(): boolean { return this.source.currentUserRole() === 'Super Admin'; }
  protected openConnectMailbox(): void {
    this.editingMailbox.set(null);
    Object.assign(this.form,{emailAddress:'',senderName:'',imapHost:'',imapPort:993,imapSecurity:'ssl_tls',imapUsername:'',imapPassword:'',smtpHost:'',smtpPort:587,smtpSecurity:'starttls',useImapCredentials:true,smtpUsername:'',smtpPassword:'',dailySendingLimit:100,status:'connected'});
    this.editorOpen.set(true);
  }
  protected editMailbox(mailbox: ConnectedMailbox): void {
    this.editingMailbox.set(mailbox);
    Object.assign(this.form,{dailySendingLimit:mailbox.dailySendingLimit,status:mailbox.status==='connected'?'connected':'disabled'});
    this.editorOpen.set(true);
  }
  protected closeEditor(): void { if(!this.saving())this.editorOpen.set(false); }
  protected async saveMailbox(): Promise<void> {
    if(this.saving())return;
    this.saving.set(true);this.source.mailboxError.set('');
    try {
      const editing=this.editingMailbox();
      if(editing){
        await this.mailboxesApi.update(editing.id,{dailySendingLimit:Number(this.form.dailySendingLimit),status:this.form.status});
        this.source.showToast('Mailbox settings updated');
      } else {
        await this.mailboxesApi.connect({...this.form,dailySendingLimit:Number(this.form.dailySendingLimit)});
        this.source.showToast('Mailbox connected');
      }
      this.editorOpen.set(false);
      await this.source.loadMailboxes();
    } catch(error) {
      this.source.mailboxError.set(error instanceof MailboxRequestError||error instanceof Error?error.message:'Mailbox settings could not be saved.');
    } finally { this.saving.set(false); }
  }
}