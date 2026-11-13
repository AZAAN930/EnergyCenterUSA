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
  customFields?: Record<string, string> | null;
}

export interface ProspectsPage {
  items: ApiProspect[];
  totalCount: number;
  availableTotalCount: number;
  page: number;
  pageSize: number;
  followUpNeededCount: number;
  noResponseCount: number;
  engagedOpenedCount: number;
  repliesToHandleCount: number;
  customFieldColumns?: string[];
}

export interface ProspectMapPoint {
  id: number;
  name: string;
  type: string;
  status: string;
  zipcode: string;
  address: string | null;
  website: string | null;
  latitude: number;
  longitude: number;
}

export interface ProspectMapResponse {
  items: ProspectMapPoint[];
  omittedCount: number;
}

export interface OverviewProspect {
  id: number;
  name: string;
  type: string;
  zipcode: string | null;
  status: string;
  createdAt: string;
  updatedAt: string;
}

export interface OverviewActivity {
  date: string;
  prospects: number;
  sent: number;
  opened: number;
}

export interface OverviewRanking {
  label: string;
  value: number;
}

export interface ProspectOverviewResponse {
  prospects: OverviewProspect[];
  activity: OverviewActivity[];
  totalCount: number;
  queuedCount: number;
  sentCount: number;
  openedCount: number;
  campaignSentCount: number;
  campaignOpenCount: number;
  campaignReplyCount: number;
  mapPoints: ProspectMapPoint[];
  omittedCount: number;
  categories: OverviewRanking[];
  cities: OverviewRanking[];
}

export interface ProspectDateFilters {
  ownerUserId?: string;
  createdFrom?: string;
  createdTo?: string;
  updatedFrom?: string;
  updatedTo?: string;
  searchField?: 'all' | 'id' | 'name' | 'type' | 'zipcode' | 'status' | 'email';
  search?: string;
  kpi?: 'queued' | 'sent' | 'opened' | 'replied';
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
    if (filters.kpi) params = params.set('kpi', filters.kpi);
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

  getMap(filters: Pick<ProspectDateFilters, 'ownerUserId' | 'createdFrom' | 'createdTo'> = {}): Promise<ProspectMapResponse> {
    const token = this.auth.accessToken;
    if (!token) return Promise.reject(new Error('Your session has expired. Please sign in again.'));
    let params = new HttpParams();
    if (filters.ownerUserId) params = params.set('ownerUserId', filters.ownerUserId);
    if (filters.createdFrom) params = params.set('createdFrom', filters.createdFrom);
    if (filters.createdTo) params = params.set('createdTo', filters.createdTo);
    return firstValueFrom(this.http.get<ProspectMapResponse>(`${this.apiUrl}/map`, {
      params,
      headers: { Authorization: `Bearer ${token}` },
    }));
  }

  getOverview(filters: Pick<ProspectDateFilters, 'ownerUserId' | 'createdFrom' | 'createdTo'> = {}): Promise<ProspectOverviewResponse> {
    const token = this.auth.accessToken;
    if (!token) return Promise.reject(new Error('Your session has expired. Please sign in again.'));
    let params = new HttpParams().set('timezoneOffsetMinutes', new Date().getTimezoneOffset());
    if (filters.ownerUserId) params = params.set('ownerUserId', filters.ownerUserId);
    if (filters.createdFrom) params = params.set('createdFrom', filters.createdFrom);
    if (filters.createdTo) params = params.set('createdTo', filters.createdTo);
    return firstValueFrom(this.http.get<ProspectOverviewResponse>(`${this.apiUrl}/overview`, {
      params,
      headers: { Authorization: `Bearer ${token}` },
    }));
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

  sendEmail(id: number): Promise<ApiProspect> {
    return firstValueFrom(
      this.http.post<ApiProspect>(`${this.apiUrl}/${id}/send-email`, null, {
        headers: this.headers(),
      }),
    );
  }

  private headers(): Record<string, string> {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${token}` };
  }
}
