import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { catchError, from, switchMap, throwError } from 'rxjs';
import { AuthService } from './auth.service';
import { API_BASE_URL } from './api.config';
import { TenantContextService } from './tenant-context.service';

export const tenantContextInterceptor: HttpInterceptorFn = (request, next) => {
  const auth = inject(AuthService);
  const companyId = sessionStorage.getItem(TenantContextService.storageKey);
  const contextualRequest = companyId
    ? request.clone({ setHeaders: { 'X-Company-Id': companyId } })
    : request;
  const revokeAccess = (error: HttpErrorResponse) => {
    sessionStorage.removeItem(AuthService.storageKey);
    sessionStorage.removeItem(TenantContextService.storageKey);
    window.dispatchEvent(
      new CustomEvent('ecusa:tenant-access-revoked', {
        detail: {
          message:
            error.status === 401
              ? 'Your session is no longer active. Please sign in again.'
              : 'Your company access was suspended or revoked. Contact an administrator.',
        },
      }),
    );
  };
  return next(contextualRequest).pipe(
    catchError((error: unknown) => {
      if (error instanceof HttpErrorResponse) {
        const code = error.error?.code;
        const authRequest = request.url.startsWith(`${API_BASE_URL}/auth/`);
        if (error.status === 401 && !authRequest) {
          return from(auth.refreshSession()).pipe(
            catchError((refreshError: unknown) => {
              // Do not turn a brief network interruption during local rebuild/HMR
              // into a logout. Only a confirmed auth rejection revokes the session.
              if (
                refreshError instanceof HttpErrorResponse
                && (refreshError.status === 401 || refreshError.status === 403)
              ) revokeAccess(refreshError);
              return throwError(() => refreshError);
            }),
            switchMap(() => {
              const token = auth.accessToken;
              if (!token) return throwError(() => error);
              return next(contextualRequest.clone({
                setHeaders: { Authorization: `Bearer ${token}` },
              })).pipe(
                catchError((retryError: unknown) => {
                  if (retryError instanceof HttpErrorResponse && retryError.status === 401)
                    revokeAccess(retryError);
                  return throwError(() => retryError);
                }),
              );
            }),
          );
        }
        if (
          (!authRequest && error.status === 401) ||
          ['inactive_user', 'inactive_company', 'inactive_membership', 'company_not_found'].includes(code)
        ) revokeAccess(error);
      }
      return throwError(() => error);
    }),
  );
};
