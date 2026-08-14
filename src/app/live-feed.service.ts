import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { AuthService } from './auth.service';
import { API_BASE_URL } from './api.config';

export interface ApiLiveFeedRecord {
  id: number;
  displayId: string;
  name: string;
  type: string;
  phone: string | null;
  email: string | null;
  address: string | null;
  zipcode: string | null;
  status: string;
  openedAt: string;
  createdAt: string;
  emailSubject: string | null;
  emailBody: string | null;
  updatedAt: string;
}

export interface LiveFeedPage {
  items: ApiLiveFeedRecord[];
  totalCount: number;
  page: number;
  pageSize: number;
}

@Injectable({ providedIn: 'root' })
export class LiveFeedService {
  private readonly apiUrl = `${API_BASE_URL}/live-feed`;

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  getPage(page: number, pageSize: number, status?: string, type?: string): Promise<LiveFeedPage> {
    const token = this.auth.accessToken;
    if (!token) return Promise.reject(new Error('Your session has expired. Please sign in again.'));

    let params = new HttpParams().set('page', page).set('pageSize', pageSize);
    if (status) params = params.set('status', status);
    if (type) params = params.set('type', type);

    return firstValueFrom(
      this.http.get<LiveFeedPage>(this.apiUrl, {
        params,
        headers: { Authorization: `Bearer ${token}` },
      }),
    );
  }
}
