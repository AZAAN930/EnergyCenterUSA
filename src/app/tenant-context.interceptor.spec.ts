import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { firstValueFrom } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';
import { tenantContextInterceptor } from './tenant-context.interceptor';

describe('tenantContextInterceptor', () => {
  let controller: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([tenantContextInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    controller = TestBed.inject(HttpTestingController);
    sessionStorage.setItem(AuthService.storageKey, 'expired-token');
  });

  afterEach(() => {
    controller.verify();
    sessionStorage.clear();
  });

  it('refreshes an expired token and retries the failed production action once', async () => {
    const client = TestBed.inject(HttpClient);
    const result = firstValueFrom(client.post(`${API_BASE_URL}/campaigns/12/test`, {}, {
      headers: { Authorization: 'Bearer expired-token' },
    }));

    const failed = controller.expectOne(`${API_BASE_URL}/campaigns/12/test`);
    expect(failed.request.headers.get('Authorization')).toBe('Bearer expired-token');
    failed.flush({}, { status: 401, statusText: 'Unauthorized' });
    await new Promise((resolve) => setTimeout(resolve));

    const refresh = controller.expectOne(`${API_BASE_URL}/auth/refresh`);
    expect(refresh.request.withCredentials).toBeTrue();
    refresh.flush({
      accessToken: 'fresh-token',
      expiresAt: new Date(Date.now() + 300_000).toISOString(),
      user: {
        id: 'user-1', email: 'user@example.com', username: 'user', fullName: 'User',
        roles: ['user'], modules: ['prospects'], mustChangePassword: false,
      },
    });
    await new Promise((resolve) => setTimeout(resolve));

    const retried = controller.expectOne(`${API_BASE_URL}/campaigns/12/test`);
    expect(retried.request.headers.get('Authorization')).toBe('Bearer fresh-token');
    retried.flush(null);

    await expectAsync(result).toBeResolved();
  });

  it('does not revoke the active client state when login rejects credentials', async () => {
    const client = TestBed.inject(HttpClient);
    const accessRevoked = jasmine.createSpy('accessRevoked');
    window.addEventListener('ecusa:tenant-access-revoked', accessRevoked);
    const result = firstValueFrom(client.post(`${API_BASE_URL}/auth/login`, {
      identifier: 'user', password: 'incorrect',
    }));

    controller.expectOne(`${API_BASE_URL}/auth/login`).flush(
      { message: 'Invalid username/email or password.' },
      { status: 401, statusText: 'Unauthorized' },
    );

    await expectAsync(result).toBeRejected();
    expect(sessionStorage.getItem(AuthService.storageKey)).toBe('expired-token');
    expect(accessRevoked).not.toHaveBeenCalled();
    window.removeEventListener('ecusa:tenant-access-revoked', accessRevoked);
  });
});
