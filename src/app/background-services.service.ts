import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom, Observable } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export interface BackgroundServiceConfiguration {
  code: string;
  name: string;
  webhookUrl: string;
  updatedAt: string;
}

export interface BackgroundServicesConfiguration {
  scraper: BackgroundServiceConfiguration;
  sendEmail: BackgroundServiceConfiguration;
  scraperConfiguration?: ScraperConfiguration;
}
export interface ScraperConfiguration { discoveryProvider:string; googlePlacesBaseUrl:string|null; googlePlacesApiKeyConfigured:boolean; serperBaseUrl:string|null; serperApiKeyConfigured:boolean; intentProvider:string; primaryBaseUrl:string|null; primaryModel:string|null; primaryApiKeyConfigured:boolean; fallbackProvider:string|null; fallbackBaseUrl:string|null; fallbackModel:string|null; fallbackApiKeyConfigured:boolean; updatedAt:string; }

export interface UpdateBackgroundServicesRequest {
  scraperWebhookUrl: string;
  sendEmailWebhookUrl: string;
  discoveryProvider:string; googlePlacesBaseUrl:string; googlePlacesApiKey:string; serperBaseUrl:string; serperApiKey:string; intentProvider:string; primaryBaseUrl:string; primaryModel:string; primaryApiKey:string; fallbackProvider:string; fallbackBaseUrl:string; fallbackModel:string; fallbackApiKey:string;
}

export interface GooglePlacesApiKeyTestResult {
  valid: boolean;
  httpStatus: number;
  status: string;
  message: string;
  resultCount: number;
}

@Injectable({ providedIn: 'root' })
export class BackgroundServicesService {
  private readonly apiUrl = `${API_BASE_URL}/background-services`;

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  getConfiguration(): Promise<BackgroundServicesConfiguration> {
    return this.send(
      this.http.get<BackgroundServicesConfiguration>(this.apiUrl, {
        headers: this.authHeaders(),
      }),
      'Background service settings could not be loaded.',
    );
  }

  updateConfiguration(
    request: UpdateBackgroundServicesRequest,
  ): Promise<BackgroundServicesConfiguration> {
    return this.send(
      this.http.put<BackgroundServicesConfiguration>(this.apiUrl, request, {
        headers: this.authHeaders(),
      }),
      'Background service settings could not be saved.',
    );
  }

  testGooglePlacesApiKey(apiKey: string): Promise<GooglePlacesApiKeyTestResult> {
    return this.send(
      this.http.post<GooglePlacesApiKeyTestResult>(
        `${this.apiUrl}/scraper/test-google-key`,
        { apiKey },
        { headers: this.authHeaders() },
      ),
      'The Google Places API key could not be tested.',
    );
  }

  dispatchScraper(payload: Record<string, string | string[]>): Promise<void> {
    return this.send(
      this.http.post<void>(`${this.apiUrl}/scraper/dispatch`, payload, {
        headers: this.authHeaders(),
      }),
      'The scraper service could not be reached.',
    );
  }

  dispatchSendEmail(payload: Record<string, unknown>): Promise<void> {
    return this.send(
      this.http.post<void>(`${this.apiUrl}/send-email/dispatch`, payload, {
        headers: this.authHeaders(),
      }),
      'The email service could not be reached.',
    );
  }

  private authHeaders(): { Authorization: string } {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${token}` };
  }

  private async send<T>(request: Observable<T>, fallbackMessage: string): Promise<T> {
    try {
      return await firstValueFrom(request);
    } catch (error) {
      if (error instanceof HttpErrorResponse && typeof error.error?.message === 'string') {
        throw new Error(error.error.message);
      }
      if (error instanceof HttpErrorResponse && error.status === 0) {
        throw new Error('The background service API could not be reached.');
      }
      throw new Error(fallbackMessage);
    }
  }
}
