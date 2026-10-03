import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom, Observable } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export interface MailpoolMailbox {
  id: string; companyId: string; provider: 'mailpool'; emailAddress: string; senderName: string;
  imapHost: string; imapPort: number; imapSecurity: 'ssl_tls' | 'starttls'; imapUsername: string;
  smtpHost: string; smtpPort: number; smtpSecurity: 'ssl_tls' | 'starttls';
  usesImapCredentials: boolean; smtpUsername: string | null; status: string;
  testedAt: string; createdAt: string;
}

export interface ConnectMailpoolMailboxRequest {
  emailAddress: string; senderName: string; imapHost: string; imapPort: number;
  imapSecurity: 'ssl_tls' | 'starttls'; imapUsername: string; imapPassword: string;
  smtpHost: string; smtpPort: number; smtpSecurity: 'ssl_tls' | 'starttls';
  useImapCredentials: boolean; smtpUsername: string | null; smtpPassword: string | null;
}

@Injectable({ providedIn: 'root' })
export class MailpoolMailboxesService {
  private readonly apiUrl = `${API_BASE_URL}/mailpool-mailboxes`;
  constructor(private readonly http: HttpClient, private readonly auth: AuthService) {}

  list(): Promise<MailpoolMailbox[]> {
    return this.send(this.http.get<MailpoolMailbox[]>(this.apiUrl, { headers: this.headers() }));
  }
  connect(request: ConnectMailpoolMailboxRequest): Promise<MailpoolMailbox> {
    return this.send(this.http.post<MailpoolMailbox>(this.apiUrl, request, { headers: this.headers() }));
  }
  remove(id: string): Promise<void> {
    return this.send(this.http.delete<void>(`${this.apiUrl}/${encodeURIComponent(id)}`, { headers: this.headers() }));
  }

  private headers(): { Authorization: string } {
    if (!this.auth.accessToken) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${this.auth.accessToken}` };
  }
  private async send<T>(request: Observable<T>): Promise<T> {
    try { return await firstValueFrom(request); }
    catch (error) {
      if (error instanceof HttpErrorResponse && typeof error.error?.message === 'string')
        throw new Error(error.error.message);
      if (error instanceof HttpErrorResponse && error.status === 0)
        throw new Error('The mailbox API could not be reached.');
      throw new Error('The Mailpool mailbox request failed.');
    }
  }
}
