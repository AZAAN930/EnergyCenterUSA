import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { catchError, throwError } from 'rxjs';
import { AuthService } from './auth.service';
import { TenantContextService } from './tenant-context.service';

export const tenantContextInterceptor: HttpInterceptorFn = (request, next) => {
  const companyId = sessionStorage.getItem(TenantContextService.storageKey);
  const contextualRequest = companyId
    ? request.clone({ setHeaders: { 'X-Company-Id': companyId } })
    : request;
  return next(contextualRequest).pipe(
    catchError((error: unknown) => {
      if (error instanceof HttpErrorResponse) {
        const code = error.error?.code;
        const accessLost =
          error.status === 401 ||
          ['inactive_user', 'inactive_company', 'inactive_membership', 'company_not_found'].includes(code);
        if (accessLost) {
          sessionStorage.removeItem(AuthService.storageKey);
          sessionStorage.removeItem(TenantContextService.storageKey);
          window.dispatchEvent(
            new CustomEvent('ecusa:tenant-access-revoked', {
              detail: {
                message:
                  error.status === 401
                    ? 'Your session expired. Please sign in again.'
                    : 'Your company access was suspended or revoked. Contact an administrator.',
              },
            }),
          );
        }
      }
      return throwError(() => error);
    }),
  );
};
