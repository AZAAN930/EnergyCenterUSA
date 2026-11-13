import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, effect, signal } from '@angular/core';
import { firstValueFrom, Observable } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';
import { TenantContextService } from './tenant-context.service';

export interface ConnectedMailbox {
  id: string; companyId: string; provider: 'imap_smtp'; emailAddress: string; senderName: string;
  imapHost: string; imapPort: number; imapSecurity: 'ssl_tls' | 'starttls'; imapUsername: string;
  smtpHost: string; smtpPort: number; smtpSecurity: 'ssl_tls' | 'starttls';
  usesImapCredentials: boolean; smtpUsername: string | null; status: string;
  connectivityStatus: 'connected' | 'disconnected' | 'unchecked';
  connectivityIssue?: 'credential_encryption'|'mailbox_unavailable'|'authentication_failed'|'timeout'|'provider_unavailable'|'check_failed'|null;
  testedAt: string; createdAt: string; dailySendingLimit: number; usedToday: number;
  companyDailySendingLimit: number; companyUsedToday: number;
}
export interface DeliveryFailureMetadata { isDeliveryFailure:boolean; failedRecipient:string|null; failureReason:string|null; isPermanentFailure:boolean; }
export interface MailboxMessageSummary extends DeliveryFailureMetadata { id:number; mailboxId?:string; mailboxEmail?:string; from:string; subject:string; preview:string; receivedAt:string; isRead:boolean; hasAttachments:boolean; }
export interface MailboxReply { messageId:string; body:string; sentAt:string; }
export interface InboxThreadMessage { id:number; from:string; body:string; htmlBody:string|null; receivedAt:string; isOutgoing:boolean; deliveryStatus:string; }
export interface MailboxMessage extends DeliveryFailureMetadata { threadMessages?:InboxThreadMessage[]; replies?:MailboxReply[]; replyHistoryError?:string|null; id:number; mailboxId?:string; mailboxEmail?:string; from:string; to:string[]; cc:string[]; subject:string; body:string; htmlBody:string|null; receivedAt:string; isRead:boolean; hasAttachments:boolean; }
export interface InboxFolderState { mailboxId:string; folder:string; initialSyncComplete:boolean; lastSyncedAt:string|null; lastError:string|null; }
export interface InboxWorkspace { databaseEnabled:boolean; items:MailboxMessageSummary[]; sync:InboxFolderState[]; hasMore:boolean; }
export interface InboxSendResult { id:number; deliveryStatus:string; }
export interface InboxContact { email:string;name:string;type:string; }
export interface InboxCampaignActivity { id:number; name:string; campaignStatus:string; enrollmentStatus:string; currentStep:number; messageCount:number; sentCount:number; lastSentAt:string|null; openCount:number; clickCount:number; statusAt:string; mailboxEmail:string; }
export interface SendMailboxMessageRequest { to:string[]; cc:string[]; subject:string; body:string; replyToMessageId:number|null; }
export interface ConnectMailboxRequest {
  mailboxId?:string;
  emailAddress:string; senderName:string; imapHost:string; imapPort:number; imapSecurity:'ssl_tls'|'starttls';
  imapUsername:string; imapPassword:string; smtpHost:string; smtpPort:number; smtpSecurity:'ssl_tls'|'starttls';
  useImapCredentials:boolean; smtpUsername:string; smtpPassword:string; dailySendingLimit:number;
}
export interface UpdateMailboxRequest { dailySendingLimit:number; status:'connected'|'disabled'; }

export class MailboxRequestError extends Error {
  constructor(message:string,readonly status:number){super(message);this.name='MailboxRequestError';}
}

@Injectable({ providedIn: 'root' })
export class ConnectedMailboxesService {
  private readonly apiUrl = `${API_BASE_URL}/mailboxes`;
  readonly databaseEnabled = signal(false);
  private readonly conversations = new Map<string, MailboxMessage>();
  private readonly requestIds = new Map<string,string>();
  private cacheScope = '';
  constructor(private readonly http: HttpClient, private readonly auth: AuthService, private readonly tenant:TenantContextService) {
    effect(() => { this.ensureScope(); });
  }

  private scope():string {
    const context=this.tenant.current();
    const user=this.auth.user();
    return JSON.stringify([user?.id,user?.modules,user?.roles,user?.mustChangePassword,context?.companyId,context?.permissions,context?.modules,this.auth.idleLocked()]);
  }
  private ensureScope():string {
    const scope=this.scope();
    if(scope!==this.cacheScope){this.clearInboxCache();this.requestIds.clear();this.cacheScope=scope;}
    return scope;
  }
  clearInboxCache():void { this.conversations.clear(); }
  invalidateMailbox(mailboxId:string):void {
    this.ensureScope();
    for(const key of this.conversations.keys())if(key.startsWith(`${mailboxId}:`))this.conversations.delete(key);
  }
  cachedMessage(mailboxId:string,id:number):MailboxMessage|undefined {
    this.ensureScope();return this.conversations.get(`${mailboxId}:${id}`);
  }
  rememberMessage(mailboxId:string,message:MailboxMessage):void {
    this.ensureScope();
    this.conversations.set(`${mailboxId}:${message.id}`,message);
    if(this.conversations.size>100)this.conversations.delete(this.conversations.keys().next().value!);
  }
  async workspace(mailboxId?:string,before?:string,beforeId?:number):Promise<InboxWorkspace> {
    const scope=this.ensureScope();
    const params:Record<string,string>={};
    if(mailboxId && mailboxId!=='all')params['mailboxId']=mailboxId;
    if(before)params['before']=before;
    if(beforeId!==undefined)params['beforeId']=String(beforeId);
    const result=await this.send(this.http.get<InboxWorkspace>(`${API_BASE_URL}/inbox/stored`,{headers:this.headers(),params}));
    if(scope!==this.scope())throw new Error('The workspace changed while loading the inbox.');
    if(result.databaseEnabled!==this.databaseEnabled()){this.clearInboxCache();this.databaseEnabled.set(result.databaseEnabled);}
    return result;
  }
  contacts(emails:string[],ownerUserId?:string):Promise<InboxContact[]> {
    return this.send(this.http.post<InboxContact[]>(`${API_BASE_URL}/inbox/stored/contacts`,emails,
      {headers:this.headers(),params:ownerUserId?{ownerUserId}:{}}));
  }
  campaignActivity(prospectId:number):Promise<InboxCampaignActivity[]> {
    return this.send(this.http.get<InboxCampaignActivity[]>(`${API_BASE_URL}/inbox/stored/prospects/${prospectId}/campaigns`,{headers:this.headers()}));
  }

  list(checkConnectivity = false): Promise<ConnectedMailbox[]> {
    const url = checkConnectivity ? `${this.apiUrl}?checkConnectivity=true` : this.apiUrl;
    return this.send(this.http.get<ConnectedMailbox[]>(url, { headers: this.headers() }));
  }
  connect(request:ConnectMailboxRequest):Promise<ConnectedMailbox>{return this.send(this.http.post<ConnectedMailbox>(this.apiUrl,request,{headers:this.headers()}));}
  update(mailboxId:string,request:UpdateMailboxRequest):Promise<void>{return this.send(this.http.patch<void>(`${this.apiUrl}/${mailboxId}`,request,{headers:this.headers()}));}  messages(mailboxId:string):Promise<MailboxMessageSummary[]>{return this.send(this.http.get<MailboxMessageSummary[]>(`${API_BASE_URL}/inbox/${mailboxId}/messages`,{headers:this.headers()}));}
  async message(mailboxId:string,messageId:number):Promise<MailboxMessage>{
    const scope=this.ensureScope();
    const path=this.databaseEnabled()?'inbox/stored':'inbox';
    const message=await this.send(this.http.get<MailboxMessage>(`${API_BASE_URL}/${path}/${mailboxId}/messages/${messageId}`,{headers:this.headers()}));
    if(scope!==this.scope())throw new Error('The workspace changed while opening the conversation.');
    this.rememberMessage(mailboxId,message);return message;
  }
  async sendMessage(mailboxId:string,request:SendMailboxMessageRequest):Promise<InboxSendResult|void>{
    const scope=this.ensureScope();
    if(!this.databaseEnabled())return this.send(this.http.post<void>(`${API_BASE_URL}/inbox/${mailboxId}/messages`,request,{headers:this.headers()}));
    const key=JSON.stringify([mailboxId,request]);
    const clientRequestId=this.requestIds.get(key)??crypto.randomUUID();
    this.requestIds.set(key,clientRequestId);
    if(this.requestIds.size>20)this.requestIds.delete(this.requestIds.keys().next().value!);
    const result=await this.send(this.http.post<InboxSendResult>(`${API_BASE_URL}/inbox/stored/${mailboxId}/messages`,{...request,clientRequestId},{headers:this.headers()}));
    if(scope!==this.scope())throw new Error('The workspace changed after sending. Check the original mailbox for delivery status.');
    if(result.deliveryStatus==='sent'||result.deliveryStatus==='failed')this.requestIds.delete(key);
    this.invalidateMailbox(mailboxId);
    return result;
  }

  private headers(): { Authorization: string } {
    if (!this.auth.accessToken) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${this.auth.accessToken}` };
  }
  private async send<T>(request: Observable<T>): Promise<T> {
    try { return await firstValueFrom(request); }
    catch (error) {
      if (error instanceof HttpErrorResponse && typeof error.error?.message === 'string')
        throw new MailboxRequestError(error.error.message,error.status);
      if (error instanceof HttpErrorResponse && error.status === 401)
        throw new MailboxRequestError('Your session expired. Please sign in again.',401);
      if (error instanceof HttpErrorResponse && error.status === 403)
        throw new MailboxRequestError('Mailbox access is not enabled for this account. Ask an administrator to enable Campaigns or Inbox access.',403);
      if (error instanceof HttpErrorResponse && error.status === 0)
        throw new Error('The mailbox service is temporarily unavailable. Please try again.');
      throw new MailboxRequestError('The mailbox request failed.',error instanceof HttpErrorResponse?error.status:0);
    }
  }
}
