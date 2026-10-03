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

export interface LiveFeedDateFilters {
  ownerUserId?: string;
  openedFrom?: string;
  openedTo?: string;
  createdFrom?: string;
  createdTo?: string;
  searchField?: 'id' | 'name' | 'type' | 'zipcode' | 'status';
  search?: string;
}

@Injectable({ providedIn: 'root' })
export class LiveFeedService {
  private readonly apiUrl = `${API_BASE_URL}/live-feed`;

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  getPage(
    page: number,
    pageSize: number,
    filters: LiveFeedDateFilters = {},
  ): Promise<LiveFeedPage> {
    const token = this.auth.accessToken;
    if (!token) return Promise.reject(new Error('Your session has expired. Please sign in again.'));

    let params = new HttpParams().set('page', page).set('pageSize', pageSize);
    if (filters.ownerUserId) params = params.set('ownerUserId', filters.ownerUserId);
    if (filters.openedFrom) params = params.set('openedFrom', filters.openedFrom);
    if (filters.openedTo) params = params.set('openedTo', filters.openedTo);
    if (filters.createdFrom) params = params.set('createdFrom', filters.createdFrom);
    if (filters.createdTo) params = params.set('createdTo', filters.createdTo);
    if (filters.search) {
      const field = filters.searchField ?? 'name';
      params = field === 'type' || field === 'status'
        ? params.set(field, filters.search)
        : params.set('searchField', field).set('search', filters.search);
    }

    return firstValueFrom(
      this.http.get<LiveFeedPage>(this.apiUrl, {
        params,
        headers: { Authorization: `Bearer ${token}` },
      }),
    );
  }
}
