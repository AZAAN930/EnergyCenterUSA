import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom, Observable } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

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
export interface MailboxMessage extends DeliveryFailureMetadata { replies?:MailboxReply[]; replyHistoryError?:string|null; id:number; mailboxId?:string; mailboxEmail?:string; from:string; to:string[]; cc:string[]; subject:string; body:string; htmlBody:string|null; receivedAt:string; isRead:boolean; hasAttachments:boolean; }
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
  constructor(private readonly http: HttpClient, private readonly auth: AuthService) {}

  list(checkConnectivity = false): Promise<ConnectedMailbox[]> {
    const url = checkConnectivity ? `${this.apiUrl}?checkConnectivity=true` : this.apiUrl;
    return this.send(this.http.get<ConnectedMailbox[]>(url, { headers: this.headers() }));
  }
  connect(request:ConnectMailboxRequest):Promise<ConnectedMailbox>{return this.send(this.http.post<ConnectedMailbox>(this.apiUrl,request,{headers:this.headers()}));}
  update(mailboxId:string,request:UpdateMailboxRequest):Promise<void>{return this.send(this.http.patch<void>(`${this.apiUrl}/${mailboxId}`,request,{headers:this.headers()}));}  messages(mailboxId:string):Promise<MailboxMessageSummary[]>{return this.send(this.http.get<MailboxMessageSummary[]>(`${API_BASE_URL}/inbox/${mailboxId}/messages`,{headers:this.headers()}));}
  message(mailboxId:string,messageId:number):Promise<MailboxMessage>{return this.send(this.http.get<MailboxMessage>(`${API_BASE_URL}/inbox/${mailboxId}/messages/${messageId}`,{headers:this.headers()}));}
  sendMessage(mailboxId:string,request:SendMailboxMessageRequest):Promise<void>{return this.send(this.http.post<void>(`${API_BASE_URL}/inbox/${mailboxId}/messages`,request,{headers:this.headers()}));}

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
