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
  private static readonly expiryKey = 'ecusa-access-token-expires-at';
  private readonly apiUrl = `${API_BASE_URL}/auth`;
  readonly user = signal<AuthUser | null>(null);
  readonly checkingSession = signal(true);
  readonly idleLocked = signal(false);
  private refreshTimer?: number;
  private refreshPromise?: Promise<void>;

  constructor(private readonly http: HttpClient) {}

  get accessToken(): string | null {
    return sessionStorage.getItem(AuthService.storageKey);
  }

  async restoreSession(): Promise<void> {
    try {
      const token = this.accessToken;
      if (!token) {
        await this.refreshSession();
      } else {
        try {
          const user = await firstValueFrom(
            this.http.get<AuthUser>(`${this.apiUrl}/me`, {
              headers: { Authorization: `Bearer ${token}` },
            }),
          );
          this.user.set(user);
          this.scheduleRefresh();
        } catch {
          await this.refreshSession();
        }
      }
    } catch (error) {
      // A local rebuild can briefly interrupt requests. Preserve the token for
      // transient/network failures and clear it only when the API confirms that
      // the session is no longer valid.
      if (this.isDefinitiveAuthFailure(error)) this.clearAccessToken();
    } finally {
      this.checkingSession.set(false);
    }
  }

  async login(identifier: string, password: string, rememberMe = false): Promise<AuthUser> {
    try {
      const response = await firstValueFrom(
        this.http.post<LoginResponse>(`${this.apiUrl}/login`, { identifier, password, rememberMe }, { withCredentials: true }),
      );
      this.accept(response);
      this.idleLocked.set(false);
      return response.user;
    } catch (error) {
      if (error instanceof HttpErrorResponse && error.status === 0) {
        throw new Error('Cannot reach the login service. Make sure the backend API is running.');
      }
      if (error instanceof HttpErrorResponse && error.status === 429) {
        const retryAfter = Number(error.headers.get('Retry-After'));
        const wait = Number.isFinite(retryAfter) && retryAfter > 0
          ? ` Try again in ${Math.ceil(retryAfter)} seconds.`
          : ' Please wait a minute and try again.';
        throw new Error(`Too many sign-in attempts from this network.${wait}`);
      }
      if (error instanceof HttpErrorResponse && error.status >= 500) {
        throw new Error('The login service encountered a server error. Please try again shortly.');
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
          { headers: { Authorization: `Bearer ${token}` }, withCredentials: true },
        ),
      );
      this.accept(response);
      return response.user;
    } catch (error) {
      if (error instanceof HttpErrorResponse && typeof error.error?.message === 'string') {
        throw new Error(error.error.message);
      }
      throw new Error('The password could not be changed. Please try again.');
    }
  }

  async completeTemporaryPassword(newPassword: string): Promise<AuthUser> {
    const token=this.accessToken;
    if(!token)throw new Error('Your session has expired. Please sign in again.');
    try {
      const response=await firstValueFrom(this.http.post<LoginResponse>(`${this.apiUrl}/complete-temporary-password`,{newPassword},{headers:{Authorization:`Bearer ${token}`},withCredentials:true}));
      this.accept(response);
      return response.user;
    } catch(error) {
      if(error instanceof HttpErrorResponse&&typeof error.error?.message==='string')throw new Error(error.error.message);
      throw new Error('The temporary password could not be replaced. Please sign in again.');
    }
  }

  logout(): void {
    void firstValueFrom(this.http.post(`${this.apiUrl}/logout`, {}, { withCredentials: true })).catch(() => undefined);
    this.clearAccessToken();
    sessionStorage.removeItem('ecusa-company-id');
    this.user.set(null);
    this.idleLocked.set(false);
  }

  lockForIdle(): void {
    this.clearAccessToken();
    this.idleLocked.set(true);
  }

  async reauthenticate(password: string): Promise<AuthUser> {
    const identifier=this.user()?.username;
    if(!identifier) throw new Error('Your session has expired. Please sign in again.');
    return this.login(identifier,password);
  }

  refreshSession(): Promise<void> {
    if (!this.refreshPromise) {
      this.refreshPromise = this.refresh().finally(() => this.refreshPromise = undefined);
    }
    return this.refreshPromise;
  }

  private async refresh(): Promise<void> {
    const response=await firstValueFrom(this.http.post<LoginResponse>(`${this.apiUrl}/refresh`,{}, {withCredentials:true}));
    this.accept(response);
  }

  private accept(response: LoginResponse): void {
    sessionStorage.setItem(AuthService.storageKey,response.accessToken);
    if(response.expiresAt) sessionStorage.setItem(AuthService.expiryKey,response.expiresAt);
    this.user.set(response.user);
    this.scheduleRefresh();
  }

  private scheduleRefresh(): void {
    if(this.refreshTimer) window.clearTimeout(this.refreshTimer);
    const expires=Date.parse(sessionStorage.getItem(AuthService.expiryKey) ?? '');
    if(!Number.isFinite(expires)) return;
    const delay=Math.max(5_000,expires-Date.now()-60_000);
    this.refreshTimer=window.setTimeout(() => {
      if(this.idleLocked()) return;
      void this.refreshSession().catch(() => this.lockForIdle());
    },delay);
  }

  private isDefinitiveAuthFailure(error: unknown): boolean {
    return error instanceof HttpErrorResponse && (error.status === 401 || error.status === 403);
  }

  private clearAccessToken(): void {
    if(this.refreshTimer) window.clearTimeout(this.refreshTimer);
    this.refreshTimer=undefined;
    sessionStorage.removeItem(AuthService.storageKey);
    sessionStorage.removeItem(AuthService.expiryKey);
  }
}
