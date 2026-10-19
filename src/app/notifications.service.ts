import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export interface AppNotification {
  id: number;
  kind: string;
  title: string;
  message: string;
  prospectId: number | null;
  campaignId: number | null;
  createdAt: string;
  read: boolean;
}

export interface NotificationsPage {
  items: AppNotification[];
  unreadCount: number;
  nextCursor: number | null;
}

@Injectable({ providedIn: 'root' })
export class NotificationsService {
  private readonly apiUrl = `${API_BASE_URL}/notifications`;

  constructor(private readonly http: HttpClient, private readonly auth: AuthService) {}

  getPage(pageSize = 50, beforeId?: number): Promise<NotificationsPage> {
    let params = new HttpParams().set('pageSize', pageSize);
    if (beforeId) params = params.set('beforeId', beforeId);
    return firstValueFrom(this.http.get<NotificationsPage>(this.apiUrl, { params, headers: this.headers() }));
  }

  markRead(id: number): Promise<void> {
    return firstValueFrom(this.http.post<void>(`${this.apiUrl}/${id}/read`, null, { headers: this.headers() }));
  }

  markAllRead(): Promise<void> {
    return firstValueFrom(this.http.post<void>(`${this.apiUrl}/read-all`, null, { headers: this.headers() }));
  }

  dismissAll(): Promise<void> {
    return firstValueFrom(this.http.delete<void>(this.apiUrl, { headers: this.headers() }));
  }

  private headers(): { Authorization: string } {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${token}` };
  }
}
