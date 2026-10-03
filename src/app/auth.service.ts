import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { API_BASE_URL } from './api.config';

export interface AuthUser {
  id: string;
  email: string;
  username: string;
  fullName: string;
  roles: string[];
  modules: string[];
  mustChangePassword: boolean;
}

interface LoginResponse {
  accessToken: string;
  expiresAt: string | null;
  user: AuthUser;
}

@Injectable({ providedIn: 'root' })
export class AuthService {
  static readonly storageKey = 'ecusa-access-token';
  private readonly apiUrl = `${API_BASE_URL}/auth`;
  readonly user = signal<AuthUser | null>(null);
  readonly checkingSession = signal(true);

  constructor(private readonly http: HttpClient) {}

  get accessToken(): string | null {
    return sessionStorage.getItem(AuthService.storageKey);
  }

  async restoreSession(): Promise<void> {
    const token = sessionStorage.getItem(AuthService.storageKey);
    if (!token) {
      this.checkingSession.set(false);
      return;
    }

    try {
      const user = await firstValueFrom(
        this.http.get<AuthUser>(`${this.apiUrl}/me`, {
          headers: { Authorization: `Bearer ${token}` },
        }),
      );
      this.user.set(user);
    } catch {
      sessionStorage.removeItem(AuthService.storageKey);
    } finally {
      this.checkingSession.set(false);
    }
  }

  async login(identifier: string, password: string): Promise<AuthUser> {
    try {
      const response = await firstValueFrom(
        this.http.post<LoginResponse>(`${this.apiUrl}/login`, { identifier, password }),
      );
      sessionStorage.setItem(AuthService.storageKey, response.accessToken);
      this.user.set(response.user);
      return response.user;
    } catch (error) {
      if (error instanceof HttpErrorResponse && error.status === 0) {
        throw new Error('Cannot reach the login service. Make sure the backend API is running.');
      }
      if (error instanceof HttpErrorResponse && error.status === 429) {
        throw new Error('Too many login attempts. Please wait a minute and try again.');
      }
      throw new Error('The username/email or password is incorrect.');
    }
  }

  async changePassword(currentPassword: string, newPassword: string): Promise<AuthUser> {
    const token = this.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    try {
      const response = await firstValueFrom(
        this.http.post<LoginResponse>(
          `${this.apiUrl}/change-password`,
          { currentPassword, newPassword },
          { headers: { Authorization: `Bearer ${token}` } },
        ),
      );
      sessionStorage.setItem(AuthService.storageKey, response.accessToken);
      this.user.set(response.user);
      return response.user;
    } catch (error) {
      if (error instanceof HttpErrorResponse && typeof error.error?.message === 'string') {
        throw new Error(error.error.message);
      }
      throw new Error('The password could not be changed. Please try again.');
    }
  }

  logout(): void {
    sessionStorage.removeItem(AuthService.storageKey);
    sessionStorage.removeItem('ecusa-company-id');
    this.user.set(null);
  }
}
