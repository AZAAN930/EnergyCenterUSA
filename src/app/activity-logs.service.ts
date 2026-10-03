import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export interface ActivityLogRecord {
  id: number;
  eventType: string;
  source: string;
  prospectId: number | null;
  prospectDisplayId: string | null;
  prospectName: string | null;
  oldStatus: string | null;
  newStatus: string | null;
  message: string;
  actor: string;
  createdAt: string;
}

export interface ActivityLogsPage {
  items: ActivityLogRecord[];
  totalCount: number;
  page: number;
  pageSize: number;
}

export interface ScraperRunActivity {
  mode: 'single_zip' | 'bulk_import' | 'scheduled';
  state: 'started' | 'completed' | 'failed';
  zipCount: number;
  zipCode?: string;
  zipCodes?: string[];
  businessType?: string;
  fileName?: string;
  schedule?: string;
  errorMessage?: string;
}

@Injectable({ providedIn: 'root' })
export class ActivityLogsService {
  private readonly apiUrl = `${API_BASE_URL}/activity-logs`;

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  getPage(
    page: number,
    pageSize: number,
    source?: string,
    eventType?: string,
    search?: string,
    ownerUserId?: string,
  ): Promise<ActivityLogsPage> {
    const token = this.requireToken();
    let params = new HttpParams().set('page', page).set('pageSize', pageSize);
    if (source) params = params.set('source', source);
    if (eventType) params = params.set('eventType', eventType);
    if (search) params = params.set('search', search);
    if (ownerUserId) params = params.set('ownerUserId', ownerUserId);

    return firstValueFrom(
      this.http.get<ActivityLogsPage>(this.apiUrl, {
        params,
        headers: { Authorization: `Bearer ${token}` },
      }),
    );
  }

  recordScraperRun(activity: ScraperRunActivity): Promise<ActivityLogRecord> {
    const token = this.requireToken();
    return firstValueFrom(
      this.http.post<ActivityLogRecord>(`${this.apiUrl}/scraper-run`, activity, {
        headers: { Authorization: `Bearer ${token}` },
      }),
    );
  }

  private requireToken(): string {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    return token;
  }
}
