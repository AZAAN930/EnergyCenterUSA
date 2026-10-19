import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';

export interface CompanySummary {
  id: string;
  name: string;
  slug: string;
  status: 'active' | 'suspended';
  activeMembers: number;
  createdAt: string;
}

export interface ActiveTenantContext {
  companyId: string;
  companyName: string;
  companySlug: string;
  userId: string;
  isSuperAdmin: boolean;
  role: string | null;
  permissions: string[];
  modules: string[];
  logoDataUrl: string | null;
  theme: 'emerald' | 'ocean' | 'royal' | 'violet' | 'rose' | 'sunset' | 'amber' | 'slate' | 'teal' | 'crimson';
}

export interface TenantCompanyOption {
  id: string;
  name: string;
  slug: string;
  role: string | null;
}

@Injectable({ providedIn: 'root' })
export class TenantContextService {
  static readonly storageKey = 'ecusa-company-id';
  readonly current = signal<ActiveTenantContext | null>(null);
  readonly companies = signal<CompanySummary[]>([]);
  readonly availableCompanies = signal<TenantCompanyOption[]>([]);

  constructor(
    private readonly http: HttpClient,
    private readonly auth: AuthService,
  ) {}

  get selectedCompanyId(): string | null {
    return sessionStorage.getItem(TenantContextService.storageKey);
  }

  async initialize(isSuperAdmin: boolean): Promise<ActiveTenantContext> {
    const available = await this.send<TenantCompanyOption[]>(
      'GET',
      `${API_BASE_URL}/tenant/companies`,
    );
    this.availableCompanies.set(available);
    const selected =
      available.find((company) => company.id === this.selectedCompanyId) ?? available[0];
    if (!selected) throw new Error('You do not have an active company membership.');
    if (isSuperAdmin) await this.getCompanies();
    return this.switchCompany(selected.id, isSuperAdmin);
  }

  async getCompanies(): Promise<CompanySummary[]> {
    const companies = await this.send<CompanySummary[]>('GET', `${API_BASE_URL}/admin/companies`);
    this.companies.set(companies);
    return companies;
  }

  async switchCompany(id: string, auditEntry = this.current()?.isSuperAdmin ?? false): Promise<ActiveTenantContext> {
    const company = this.availableCompanies().find((item) => item.id === id);
    if (!company) throw new Error('That company is no longer available to your account.');
    const previousId = this.selectedCompanyId;
    if (auditEntry)
      await this.send<CompanySummary>('POST', `${API_BASE_URL}/admin/companies/${id}/enter`, {});
    sessionStorage.setItem(TenantContextService.storageKey, id);
    try {
      const context = await this.send<ActiveTenantContext>('GET', `${API_BASE_URL}/tenant/context`);
      this.current.set(context);
      return context;
    } catch (error) {
      if (previousId) sessionStorage.setItem(TenantContextService.storageKey, previousId);
      else sessionStorage.removeItem(TenantContextService.storageKey);
      throw error;
    }
  }

  async refreshCurrent(): Promise<ActiveTenantContext> {
    const context = await this.send<ActiveTenantContext>('GET', `${API_BASE_URL}/tenant/context`);
    this.current.set(context);
    return context;
  }

  enterCompany(id: string): Promise<ActiveTenantContext> {
    return this.switchCompany(id, true);
  }

  async createCompany(name: string, slug: string): Promise<CompanySummary> {
    const company = await this.send<CompanySummary>('POST', `${API_BASE_URL}/admin/companies`, {
      name,
      slug,
    });
    this.companies.update((companies) =>
      [...companies, company].sort((a, b) => a.name.localeCompare(b.name)),
    );
    this.availableCompanies.update((companies) =>
      [...companies, { id: company.id, name: company.name, slug: company.slug, role: null }].sort(
        (a, b) => a.name.localeCompare(b.name),
      ),
    );
    return company;
  }

  async setCompanyStatus(id: string, status: 'active' | 'suspended'): Promise<void> {
    const company = await this.send<CompanySummary>(
      'PATCH',
      `${API_BASE_URL}/admin/companies/${id}`,
      { status },
    );
    this.companies.update((companies) =>
      companies.map((item) => (item.id === id ? company : item)),
    );
    if (status === 'suspended') {
      this.availableCompanies.update((companies) => companies.filter((item) => item.id !== id));
    } else if (!this.availableCompanies().some((item) => item.id === id)) {
      this.availableCompanies.update((companies) =>
        [...companies, { id: company.id, name: company.name, slug: company.slug, role: null }].sort(
          (a, b) => a.name.localeCompare(b.name),
        ),
      );
    }
  }

  async updateAgencySettings(name: string, logoDataUrl: string | null, theme: ActiveTenantContext['theme']) {
    const updated = await this.send<{ name: string; logoDataUrl: string | null; theme: ActiveTenantContext['theme'] }>(
      'PUT', `${API_BASE_URL}/tenant/agency-settings`, { name, logoDataUrl, theme });
    this.current.update((context) => context ? {
      ...context, companyName: updated.name, logoDataUrl: updated.logoDataUrl, theme: updated.theme,
    } : context);
    return updated;
  }

  clear(): void {
    sessionStorage.removeItem(TenantContextService.storageKey);
    this.current.set(null);
    this.companies.set([]);
    this.availableCompanies.set([]);
  }

  private async send<T>(method: string, url: string, body?: unknown): Promise<T> {
    const token = this.auth.accessToken;
    if (!token) throw new Error('Your session has expired. Please sign in again.');
    try {
      return await firstValueFrom(
        this.http.request<T>(method, url, {
          body,
          headers: { Authorization: `Bearer ${token}` },
        }),
      );
    } catch (error) {
      if (error instanceof HttpErrorResponse) {
        const message = error.error?.message ?? error.error?.title;
        if (typeof message === 'string') throw new Error(message);
      }
      throw new Error('Company administration could not complete this request.');
    }
  }
}
