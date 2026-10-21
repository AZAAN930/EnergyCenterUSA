import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export type CampaignAudienceType = 'all_eligible' | 'category' | 'custom';

export interface CampaignAudienceFilters {
  status?: string;
  type?: string;
  searchField?: 'all' | 'id' | 'name' | 'zipcode' | 'email';
  search?: string;
  prospectIds?: number[];
  createdFrom?: string;
  createdTo?: string;
  updatedFrom?: string;
  updatedTo?: string;
  ownerUserId?: string;
}

export interface CampaignAudienceRequest {
  audienceType: CampaignAudienceType;
  category?: string;
  categories?: string[];
  filters?: CampaignAudienceFilters;
}

export interface CampaignAudienceExclusions {
  invalidEmailCount: number;
  unsubscribedCount: number;
  alreadyEnrolledCount: number;
}

export interface CampaignAudienceOptions {
  totalEligibleCount: number;
  exclusions: CampaignAudienceExclusions;
  categories: { name: string; eligibleCount: number }[];
  batches: CampaignAudienceBatch[];
}

export interface CampaignAudienceBatch {
  id: string;
  name: string;
  createdAt: string;
  status: string;
  eligibleCount: number;
  totalCount: number;
  categories: string[];
  zipCodes: string[];
}

export interface CampaignAudiencePreview {
  eligibleCount: number;
  exclusions: CampaignAudienceExclusions;
  prospects: CampaignAudienceProspect[];
}

export interface CampaignAudienceProspect {
  id: number;
  displayId: string;
  name: string;
  type: string;
  email: string;
  address?: string | null;
  zipcode?: string | null;
  status?: string;
  sourceJobId?: string | null;
  customFields?: Record<string, string>;
}

export interface CampaignStep {
  id?: number;
  position?: number;
  delayMinutes: number;
  subject: string;
  htmlBody: string;
  plainTextBody: string;
  delayMode?: 'fixed' | 'random' | 'fixed_time' | 'random_time';
  delayMaxMinutes?: number | null;
  sendTimeStart?: string | null;
  sendTimeEnd?: string | null;
}

export interface CampaignRecipientStatus {
  prospect: CampaignAudienceProspect;
  enrollmentStatus: string;
  currentStep: number;
  messageCount: number;
  sentCount: number;
  lastSentAt: string | null;
  openCount: number;
  clickCount: number;
  statusAt: string;
  mailboxEmail: string;
  unsubscribeFeedbackCode?: string | null;
  unsubscribeFeedbackText?: string | null;
}

export interface CampaignDraft {
  id: number;
  name: string;
  status: CampaignStatus;
  mailboxId: string;
  mailboxIds?: string[];
  sendingTimezone: string;
  sendingDays: number;
  sendingStartTime: string;
  sendingEndTime: string;
  dailySendLimit: number;
  usedToday?: number;
  minSendIntervalSeconds: number;
  trackOpens: boolean;
  trackLinks: boolean;
  audienceType: CampaignAudienceType;
  createdAt: string;
  updatedAt: string;
  audience?: CampaignAudienceRequest;
  steps?: CampaignStep[];
  enrolledProspects?: CampaignAudienceProspect[];
  recipientStatuses?: CampaignRecipientStatus[];
  pauseReason?: string | null;
}

export interface DailyEmailUsage {
  usedToday: number;
  dailyLimit: number;
}

export interface CampaignProspectImportRow {
  name: string;
  type: string;
  email: string;
  phone?: string;
  address?: string;
  website?: string;
  zipcode?: string;
  status?: string;
  emailSubject?: string;
  emailBody?: string;
  latitude?: number;
  longitude?: number;
  customFields?: Record<string, string>;
}

export interface CampaignProspectImportResult {
  prospects: import('./prospects.service').ApiProspect[];
  createdCount: number;
  existingCount: number;
  suppressedCount: number;
  duplicateRowCount: number;
  nonEmailableCount: number;
}

export interface CampaignLaunchResult {
  campaignId: number;
  status: string;
  eligibleCount: number;
  exclusions: CampaignAudienceExclusions;
  startsAt: string;
}

export interface CampaignLaunchRequest {
  mode: 'now' | 'scheduled';
  startDate?: string;
  startTime?: string;
}

export type CampaignStatus = 'draft' | 'scheduled' | 'running' | 'paused' | 'completed' | 'cancelled';

export interface CampaignSummary {
  id: number;
  name: string;
  status: CampaignStatus;
  mailboxId: string;
  mailboxEmail: string;
  audienceType: CampaignAudienceType;
  trackOpens: boolean;
  trackLinks: boolean;
  emailCount: number;
  audienceSize: number;
  sentCount: number;
  deliveredCount: number | null;
  openCount: number | null;
  replyCount: number;
  clickCount: number | null;
  bounceCount: number;
  unsubscribeCount: number;
  completedCount: number;
  launchedAt: string | null;
  createdAt: string;
  updatedAt: string;
  nextSendAt: string | null;
}

export interface CampaignResults extends Omit<CampaignSummary, 'id' | 'mailboxId' | 'audienceType' | 'createdAt' | 'updatedAt' | 'nextSendAt'> {
  campaignId: number;
}

export interface CreateCampaignRequest {
  name: string;
  mailboxIds: string[];
  sendingTimezone: string;
  audience: CampaignAudienceRequest;
  sendingDays?: number;
  sendingStartTime?: string;
  sendingEndTime?: string;
  dailySendLimit?: number;
  minSendIntervalSeconds?: number;
  trackOpens?: boolean;
  trackLinks?: boolean;
}

export interface UpdateCampaignRequest {
  name: string;
  mailboxIds: string[];
  sendingTimezone: string;
  steps: CampaignStep[];
  audience?: CampaignAudienceRequest;
  sendingDays?: number;
  sendingStartTime?: string;
  sendingEndTime?: string;
  dailySendLimit?: number;
  minSendIntervalSeconds?: number;
  trackOpens?: boolean;
  trackLinks?: boolean;
}

@Injectable({ providedIn: 'root' })
export class CampaignsService {
  private readonly apiUrl = `${API_BASE_URL}/campaigns`;

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  getAudienceOptions(): Promise<CampaignAudienceOptions> {
    return firstValueFrom(
      this.http.get<CampaignAudienceOptions>(`${this.apiUrl}/audience-options`, {
        headers: this.headers(),
      }),
    );
  }

  importProspects(rows: CampaignProspectImportRow[]): Promise<CampaignProspectImportResult> {
    return this.send(this.http.post<CampaignProspectImportResult>(
      `${this.apiUrl}/import-prospects`, { rows }, { headers: this.headers() },
    ));
  }

  list(status?: CampaignStatus): Promise<CampaignSummary[]> {
    return this.send(
      this.http.get<CampaignSummary[]>(this.apiUrl, {
        headers: this.headers(),
        params: status ? { status } : {},
      }),
    );
  }

  dailyEmailUsage(): Promise<DailyEmailUsage> {
    return this.send(this.http.get<DailyEmailUsage>(`${this.apiUrl}/daily-email-usage`, { headers: this.headers() }));
  }

  results(id: number): Promise<CampaignResults> {
    return this.send(this.http.get<CampaignResults>(`${this.apiUrl}/${id}/results`, { headers: this.headers() }));
  }

  pause(id: number): Promise<void> { return this.action(id, 'pause'); }
  runNow(id: number): Promise<void> { return this.action(id, 'run-now'); }
  resume(id: number): Promise<void> { return this.action(id, 'resume'); }
  stop(id: number): Promise<void> { return this.action(id, 'stop'); }
  duplicate(id: number): Promise<CampaignDraft> {
    return this.send(this.http.post<CampaignDraft>(`${this.apiUrl}/${id}/duplicate`, null, { headers: this.headers() }));
  }

  previewAudience(request: CampaignAudienceRequest): Promise<CampaignAudiencePreview> {
    return firstValueFrom(
      this.http.post<CampaignAudiencePreview>(`${this.apiUrl}/audience-preview`, request, {
        headers: this.headers(),
      }),
    );
  }

  create(request: CreateCampaignRequest): Promise<CampaignDraft> {
    return this.send(
      this.http.post<CampaignDraft>(this.apiUrl, request, { headers: this.headers() }),
    );
  }

  get(id: number): Promise<CampaignDraft> {
    return this.send(
      this.http.get<CampaignDraft>(`${this.apiUrl}/${id}`, { headers: this.headers() }),
    );
  }

  update(id: number, request: UpdateCampaignRequest): Promise<CampaignDraft> {
    return this.send(
      this.http.put<CampaignDraft>(`${this.apiUrl}/${id}`, request, { headers: this.headers() }),
    );
  }

  sendTest(id: number, email: string, stepPosition: number): Promise<void> {
    return this.send(
      this.http.post<void>(
        `${this.apiUrl}/${id}/test`,
        { email, stepPosition },
        { headers: this.headers() },
      ),
    );
  }

  launch(id: number, request: CampaignLaunchRequest): Promise<CampaignLaunchResult> {
    return this.send(
      this.http.post<CampaignLaunchResult>(`${this.apiUrl}/${id}/launch`, request, {
        headers: this.headers(),
      }),
    );
  }

  delete(id: number): Promise<void> {
    return this.send(this.http.delete<void>(`${this.apiUrl}/${id}`, { headers: this.headers() }));
  }

  private headers(): Record<string, string> {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${token}` };
  }

  private action(id: number, action: 'pause' | 'run-now' | 'resume' | 'stop'): Promise<void> {
    return this.send(this.http.post<void>(`${this.apiUrl}/${id}/${action}`, null, { headers: this.headers() }));
  }

  private async send<T>(request: import('rxjs').Observable<T>): Promise<T> {
    try {
      return await firstValueFrom(request);
    } catch (error) {
      if (error instanceof HttpErrorResponse && typeof error.error?.message === 'string')
        throw new Error(error.error.message);
      if (error instanceof HttpErrorResponse && error.status === 0)
        throw new Error('The campaign API could not be reached.');
      throw new Error('The campaign request failed.');
    }
  }
}
