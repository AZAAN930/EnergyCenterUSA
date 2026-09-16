import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { firstValueFrom, Observable } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export interface ApiWorkspaceUser {
  id: string;
  email: string;
  username: string;
  fullName: string;
  roles: string[];
  modules: string[];
  isActive: boolean;
  isLocked: boolean;
  mustChangePassword: boolean;
  dailyProspectLimit: number | null;
  createdAt: string;
  lastLoginAt: string | null;
}

export interface CreateWorkspaceUserRequest {
  email: string;
  username: string;
  fullName: string;
  role: string;
  isActive: boolean;
  dailyProspectLimit: number | null;
  modules: string[];
}

export interface UpdateWorkspaceUserRequest {
  role: string;
  isActive: boolean;
  dailyProspectLimit: number | null;
  modules: string[];
}

export interface CreatedWorkspaceUser {
  user: ApiWorkspaceUser;
  temporaryPassword: string;
}

@Injectable({ providedIn: 'root' })
export class WorkspaceUsersService {
  private readonly apiUrl = `${API_BASE_URL}/users`;

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  getAll(): Promise<ApiWorkspaceUser[]> {
    return this.send(
      this.http.get<ApiWorkspaceUser[]>(this.apiUrl, {
        headers: this.authHeaders(),
      }),
    );
  }

  create(request: CreateWorkspaceUserRequest): Promise<CreatedWorkspaceUser> {
    return this.send(
      this.http.post<CreatedWorkspaceUser>(this.apiUrl, request, {
        headers: this.authHeaders(),
      }),
    );
  }

  update(id: string, request: UpdateWorkspaceUserRequest): Promise<ApiWorkspaceUser> {
    return this.send(
      this.http.patch<ApiWorkspaceUser>(`${this.apiUrl}/${id}`, request, {
        headers: this.authHeaders(),
      }),
    );
  }

  resetPassword(id: string): Promise<{ temporaryPassword: string }> {
    return this.send(
      this.http.post<{ temporaryPassword: string }>(
        `${this.apiUrl}/${id}/reset-password`,
        {},
        { headers: this.authHeaders() },
      ),
    );
  }

  private authHeaders(): { Authorization: string } {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    return { Authorization: `Bearer ${token}` };
  }

  private async send<T>(request: Observable<T>): Promise<T> {
    try {
      return await firstValueFrom(request);
    } catch (error) {
      if (error instanceof HttpErrorResponse && typeof error.error?.message === 'string') {
        throw new Error(error.error.message);
      }
      throw new Error('The user-management service could not complete this request.');
    }
  }
}
