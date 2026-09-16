import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom, Observable } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export interface StructuredLeadRequest {
  targetLeads: number | null;
  zipCodes: string[];
  location: string | null;
  businessTypes: string[];
  exclusions: string[];
}

export interface LeadChatConversationMessage {
  role: 'user' | 'assistant';
  content: string;
  jobId?: string | null;
  jobStatus?: string | null;
  targetLeads?: number | null;
  deliveredLeads?: number | null;
}

export interface LeadChatConversationResponse {
  conversationId: string;
  state: string;
  messages: LeadChatConversationMessage[];
  missingFields: string[];
  structuredRequest: StructuredLeadRequest | null;
  jobId: string | null;
  createdAt: string;
  updatedAt: string;
  expiresAt: string;
  isExpired: boolean;
}

export interface LeadChatConversationSummaryResponse {
  conversationId: string;
  title: string;
  state: string;
  jobId: string | null;
  updatedAt: string;
}

export interface LeadChatJobResponse {
  jobId: string;
  status: string;
  targetLeads: number;
  verifiedLeads: number;
  reservedLeads: number;
  deliveredLeads: number;
  serperRequests: number;
  currentZip: string | null;
  totalZips: number;
  exhaustedZips: number;
  failureSummary: string | null;
  createdAt: string;
  startedAt: string | null;
  updatedAt: string;
  completedAt: string | null;
}

export interface LeadChatQuotaResponse {
  dailyLimit: number | null;
  usedToday: number;
  reserved: number;
  remaining: number | null;
}

export interface LeadChatMessageRequest {
  conversationId: string | null;
  clientMessageId: string;
  message: string;
  trustedLocationHint?: unknown;
}

export interface LeadChatMessageResponse {
  conversationId: string;
  state: string;
  assistantMessage: string;
  missingFields: string[];
  structuredRequest: StructuredLeadRequest | null;
  jobId: string | null;
}

export class LeadChatRequestError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly retryable: boolean,
  ) {
    super(message);
    this.name = 'LeadChatRequestError';
  }
}

@Injectable({ providedIn: 'root' })
export class LeadChatService {
  private readonly apiUrl = `${API_BASE_URL}/lead-chat`;

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  async sendMessage(request: LeadChatMessageRequest): Promise<LeadChatMessageResponse> {
    return this.request(
      this.http.post<LeadChatMessageResponse>(`${this.apiUrl}/messages`, request, {
        headers: this.authorizationHeaders(),
      }),
    );
  }

  async getConversation(conversationId: string): Promise<LeadChatConversationResponse> {
    return this.request(
      this.http.get<LeadChatConversationResponse>(
        `${this.apiUrl}/conversations/${encodeURIComponent(conversationId)}`,
        { headers: this.authorizationHeaders() },
      ),
    );
  }

  async getConversations(): Promise<LeadChatConversationSummaryResponse[]> {
    return this.request(
      this.http.get<LeadChatConversationSummaryResponse[]>(`${this.apiUrl}/conversations`, {
        headers: this.authorizationHeaders(),
      }),
    );
  }

  async getQuota(): Promise<LeadChatQuotaResponse> {
    return this.request(
      this.http.get<LeadChatQuotaResponse>(`${this.apiUrl}/quota`, {
        headers: this.authorizationHeaders(),
      }),
    );
  }

  async getJob(jobId: string): Promise<LeadChatJobResponse> {
    return this.request(
      this.http.get<LeadChatJobResponse>(`${this.apiUrl}/jobs/${encodeURIComponent(jobId)}`, {
        headers: this.authorizationHeaders(),
      }),
    );
  }

  async cancelJob(jobId: string): Promise<LeadChatJobResponse> {
    return this.request(
      this.http.post<LeadChatJobResponse>(
        `${this.apiUrl}/jobs/${encodeURIComponent(jobId)}/cancel`,
        null,
        { headers: this.authorizationHeaders() },
      ),
    );
  }

  private authorizationHeaders(): { Authorization: string } {
    const token = this.auth.accessToken;
    if (!token) {
      throw new LeadChatRequestError(
        'Your session has expired. Please sign in again.',
        401,
        false,
      );
    }
    return { Authorization: `Bearer ${token}` };
  }

  private async request<T>(request: Observable<T>): Promise<T> {
    try {
      return await firstValueFrom(request);
    } catch (error) {
      if (error instanceof HttpErrorResponse) {
        const safeMessage = typeof error.error?.message === 'string'
          ? error.error.message
          : this.fallbackMessage(error.status);
        throw new LeadChatRequestError(
          safeMessage,
          error.status,
          error.status === 0 || error.status === 502 || error.status === 503 || error.status === 504,
        );
      }
      throw new LeadChatRequestError('The lead service could not be reached.', 0, true);
    }
  }

  private fallbackMessage(status: number): string {
    const messages: Record<number, string> = {
      400: 'Check your request and try again.',
      401: 'Your session has expired. Please sign in again.',
      404: 'This lead-search conversation could not be found.',
      409: 'This conversation changed. Review it and try again.',
      422: 'The lead service could not understand that request.',
      502: 'The lead service could not be reached.',
      503: 'The AI service is temporarily unavailable. Please try again in a moment.',
      504: 'The lead service took too long to respond.',
    };
    return messages[status] ?? 'Your message could not be sent.';
  }
}
