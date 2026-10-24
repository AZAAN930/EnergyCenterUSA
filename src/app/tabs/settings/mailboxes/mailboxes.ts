import { CommonModule } from '@angular/common';
import { Component, inject, signal, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ConnectedMailbox, ConnectedMailboxesService, MailboxRequestError } from '../../../mailboxes.service';
import { parseMailboxCredentials } from '../../../shared/mailbox-credentials';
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
  protected readonly reconnectingMailbox = signal<ConnectedMailbox | null>(null);
  protected readonly credentialPaste = signal('');
  protected readonly credentialPasteStatus = signal<{kind:'success'|'error';message:string}|null>(null);
  protected readonly form = {
    emailAddress:'',senderName:'',imapHost:'',imapPort:993,imapSecurity:'ssl_tls' as 'ssl_tls'|'starttls',
    imapUsername:'',imapPassword:'',smtpHost:'',smtpPort:587,smtpSecurity:'starttls' as 'ssl_tls'|'starttls',
    useImapCredentials:true,smtpUsername:'',smtpPassword:'',dailySendingLimit:100,status:'connected' as 'connected'|'disabled',
  };

  protected canManageMailboxes(): boolean { return this.source.currentUserRole() === 'Super Admin'; }
  protected mailboxNeedsReconnect(mailbox: ConnectedMailbox): boolean {
    return mailbox.status==='connected' && ['credential_encryption','mailbox_unavailable','authentication_failed'].includes(mailbox.connectivityIssue??'');
  }
  protected mailboxConnectionUnavailable(mailbox: ConnectedMailbox): boolean {
    return mailbox.status==='connected' && mailbox.connectivityStatus==='disconnected' && !this.mailboxNeedsReconnect(mailbox);
  }
  protected mailboxStatusLabel(mailbox: ConnectedMailbox): string {
    if(mailbox.status!=='connected')return 'Disabled';
    if(mailbox.connectivityStatus==='connected')return 'Connected';
    if(mailbox.connectivityStatus==='unchecked')return 'Not checked';
    return this.mailboxNeedsReconnect(mailbox)?'Reconnect required':'Temporarily unavailable';
  }
  protected openConnectMailbox(): void {
    this.editingMailbox.set(null);
    this.reconnectingMailbox.set(null);
    this.credentialPaste.set('');
    this.credentialPasteStatus.set(null);
    Object.assign(this.form,{emailAddress:'',senderName:'',imapHost:'',imapPort:993,imapSecurity:'ssl_tls',imapUsername:'',imapPassword:'',smtpHost:'',smtpPort:587,smtpSecurity:'starttls',useImapCredentials:true,smtpUsername:'',smtpPassword:'',dailySendingLimit:100,status:'connected'});
    this.editorOpen.set(true);
  }
  protected editMailbox(mailbox: ConnectedMailbox): void {
    this.reconnectingMailbox.set(null);
    this.editingMailbox.set(mailbox);
    Object.assign(this.form,{dailySendingLimit:mailbox.dailySendingLimit,status:mailbox.status==='connected'?'connected':'disabled'});
    this.editorOpen.set(true);
  }
  protected reconnectMailbox(mailbox: ConnectedMailbox): void {
    this.editingMailbox.set(null);
    this.reconnectingMailbox.set(mailbox);
    this.credentialPaste.set('');
    this.credentialPasteStatus.set(null);
    Object.assign(this.form,{
      emailAddress:mailbox.emailAddress,senderName:mailbox.senderName,
      imapHost:mailbox.imapHost,imapPort:mailbox.imapPort,imapSecurity:mailbox.imapSecurity,
      imapUsername:mailbox.imapUsername,imapPassword:'',
      smtpHost:mailbox.smtpHost,smtpPort:mailbox.smtpPort,smtpSecurity:mailbox.smtpSecurity,
      useImapCredentials:mailbox.usesImapCredentials,smtpUsername:mailbox.smtpUsername??'',smtpPassword:'',
      dailySendingLimit:mailbox.dailySendingLimit,status:'connected' as const,
    });
    this.editorOpen.set(true);
  }
  protected closeEditor(): void { if(!this.saving())this.editorOpen.set(false); }
  protected importCredentialPaste(raw = this.credentialPaste()): void {
    const parsed = parseMailboxCredentials(raw);
    if(!parsed.ok){this.credentialPasteStatus.set({kind:'error',message:parsed.message});return;}
    const credentials=parsed.credentials;
    Object.assign(this.form,credentials);
    this.credentialPasteStatus.set({
      kind:'success',
      message:`SMTP and IMAP settings filled${credentials.emailAddress?' with the mailbox email':''}. Review them and add the sender name.`,
    });
  }
  protected onCredentialPaste(event: ClipboardEvent): void {
    const raw=event.clipboardData?.getData('text/plain');
    if(!raw)return;
    event.preventDefault();
    this.credentialPaste.set(raw);
    this.importCredentialPaste(raw);
  }
  protected async saveMailbox(): Promise<void> {
    if(this.saving())return;
    this.saving.set(true);this.source.mailboxError.set('');
    try {
      const editing=this.editingMailbox();
      if(editing){
        await this.mailboxesApi.update(editing.id,{dailySendingLimit:Number(this.form.dailySendingLimit),status:this.form.status});
        this.source.showToast('Mailbox settings updated');
      } else {
        await this.mailboxesApi.connect({
          ...this.form,
          ...(this.reconnectingMailbox() ? {mailboxId:this.reconnectingMailbox()!.id} : {}),
          dailySendingLimit:Number(this.form.dailySendingLimit),
        });
        this.source.showToast(this.reconnectingMailbox()?'Mailbox credentials replaced and connection verified':'Mailbox connected');
      }
      this.editorOpen.set(false);
      this.reconnectingMailbox.set(null);
      await this.source.loadMailboxes();
    } catch(error) {
      const message=error instanceof MailboxRequestError||error instanceof Error?error.message:'Mailbox settings could not be saved.';
      this.source.mailboxError.set('');
      this.source.showToast(message,'error');
    } finally { this.saving.set(false); }
  }
}
