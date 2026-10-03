import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { AuthService } from './auth.service';
import { API_BASE_URL } from './api.config';

export interface ApiProspect {
  id: number;
  displayId: string;
  name: string;
  type: string;
  phone: string | null;
  email: string | null;
  address: string | null;
  website?: string | null;
  zipcode: string | null;
  status: string;
  createdAt: string;
  updatedAt: string;
  emailSubject: string | null;
  emailBody: string | null;
  sourceJobId?: string | null;
}

export interface ProspectsPage {
  items: ApiProspect[];
  totalCount: number;
  page: number;
  pageSize: number;
}

export interface ProspectDateFilters {
  ownerUserId?: string;
  createdFrom?: string;
  createdTo?: string;
  updatedFrom?: string;
  updatedTo?: string;
  searchField?: 'all' | 'id' | 'name' | 'type' | 'zipcode' | 'status' | 'email';
  search?: string;
}

@Injectable({ providedIn: 'root' })
export class ProspectsService {
  private readonly apiUrl = `${API_BASE_URL}/prospects`;

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  getPage(
    page: number,
    pageSize: number,
    filters: ProspectDateFilters = {},
  ): Promise<ProspectsPage> {
    const token = this.auth.accessToken;
    if (!token) return Promise.reject(new Error('Your session has expired. Please sign in again.'));

    let params = new HttpParams().set('page', page).set('pageSize', pageSize);
    if (filters.ownerUserId) params = params.set('ownerUserId', filters.ownerUserId);
    if (filters.createdFrom) params = params.set('createdFrom', filters.createdFrom);
    if (filters.createdTo) params = params.set('createdTo', filters.createdTo);
    if (filters.updatedFrom) params = params.set('updatedFrom', filters.updatedFrom);
    if (filters.updatedTo) params = params.set('updatedTo', filters.updatedTo);
    if (filters.search) {
      const field = filters.searchField ?? 'name';
      params =
        field === 'type' || field === 'status'
          ? params.set(field, filters.search)
          : params.set('searchField', field).set('search', filters.search);
    }
    return firstValueFrom(
      this.http.get<ProspectsPage>(this.apiUrl, {
        params,
        headers: { Authorization: `Bearer ${token}` },
      }),
    );
  }

  updateEmailContent(id: number, emailSubject: string, emailBody: string): Promise<void> {
    return firstValueFrom(
      this.http.patch<void>(
        `${this.apiUrl}/${id}/email-content`,
        { emailSubject, emailBody },
        { headers: this.headers() },
      ),
    );
  }

  updateStatus(id: number, status: 'Queued' | 'Email Sent' | 'Email Opened'): Promise<ApiProspect> {
    return firstValueFrom(
      this.http.patch<ApiProspect>(
        `${this.apiUrl}/${id}/status`,
        { status },
        { headers: this.headers() },
      ),
    );
  }

  private headers(): Record<string, string> {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${token}` };
  }
}
