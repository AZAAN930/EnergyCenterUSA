import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

describe('AuthService', () => {
  it('sends the remember-me choice when signing in', async () => {
    TestBed.configureTestingModule({
      providers: [AuthService, provideHttpClient(), provideHttpClientTesting()],
    });
    const service = TestBed.inject(AuthService);
    const http = TestBed.inject(HttpTestingController);
    const login = service.login('user@example.com', 'password', true);
    const request = http.expectOne(`${API_BASE_URL}/auth/login`);

    expect(request.request.body).toEqual({
      identifier: 'user@example.com',
      password: 'password',
      rememberMe: true,
    });
    expect(request.request.withCredentials).toBeTrue();
    request.flush({
      accessToken: 'token',
      expiresAt: null,
      user: {
        id: 'user-1',
        email: 'user@example.com',
        username: 'user',
        fullName: 'User',
        roles: ['user'],
        modules: [],
        mustChangePassword: false,
      },
    });

    await expectAsync(login).toBeResolved();
    http.verify();
    sessionStorage.clear();
  });
});
