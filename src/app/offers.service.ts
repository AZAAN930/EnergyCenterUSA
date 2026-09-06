import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export interface Offer {
  id: number;
  name: string;
  emailSubject: string;
  emailBody: string;
  isActive: boolean;
  approvalStatus: 'Pending' | 'Approved' | 'Rejected';
  createdBy: string;
  createdAt: string;
  updatedAt: string;
  reviewedBy: string | null;
  reviewedAt: string | null;
  reviewReason: string | null;
}

@Injectable({ providedIn: 'root' })
export class OffersService {
  private readonly apiUrl = `${API_BASE_URL}/offers`;
  constructor(private readonly http: HttpClient, private readonly auth: AuthService) {}

  getAll(): Promise<Offer[]> { return firstValueFrom(this.http.get<Offer[]>(this.apiUrl, { headers: this.headers() })); }
  create(name: string, emailSubject: string, emailBody: string): Promise<Offer> {
    return firstValueFrom(this.http.post<Offer>(this.apiUrl, { name, emailSubject, emailBody }, { headers: this.headers() }));
  }
  setActive(id: number, isActive: boolean): Promise<Offer> {
    return firstValueFrom(this.http.patch<Offer>(`${this.apiUrl}/${id}/status`, { isActive }, { headers: this.headers() }));
  }
  update(id: number, name: string, emailSubject: string, emailBody: string): Promise<Offer> {
    return firstValueFrom(this.http.put<Offer>(`${this.apiUrl}/${id}`, { name, emailSubject, emailBody }, { headers: this.headers() }));
  }
  delete(id: number): Promise<void> {
    return firstValueFrom(this.http.delete<void>(`${this.apiUrl}/${id}`, { headers: this.headers() }));
  }
  getPendingApprovals(): Promise<Offer[]> {
    return firstValueFrom(this.http.get<Offer[]>(`${API_BASE_URL}/offer-approvals/pending`, { headers: this.headers() }));
  }
  review(id: number, isApproved: boolean, reason: string): Promise<Offer> {
    return firstValueFrom(this.http.post<Offer>(`${API_BASE_URL}/offer-approvals/${id}/review`, { isApproved, reason }, { headers: this.headers() }));
  }
  private headers(): Record<string, string> {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${token}` };
  }
}
