import { CommonModule } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AuthService, AuthUser } from './auth.service';
import { ApiProspect, ProspectsService } from './prospects.service';

type Page = 'live-feed' | 'prospects' | 'scraper' | 'activity-logs' | 'settings';
type ScraperTab = 'single' | 'bulk' | 'scheduled';
type ActivityType = 'Email opened' | 'Called' | 'Follow-up' | 'New prospect';
type ActivityStatus = 'Completed' | 'Pending' | 'In progress';
type ProspectStatus = string;
type UserRole = 'Super Admin' | 'Administrator' | 'Manager' | 'Agent' | 'Viewer';
type UserAccountStatus = 'Active' | 'Pending' | 'Suspended';
type UserModule = 'Live Feed' | 'Prospects' | 'Scraper' | 'Activity Logs' | 'Settings';

interface Activity {
  id: number;
  date: string;
  prospect: string;
  company: string;
  activity: ActivityType;
  channel: string;
  status: ActivityStatus;
  owner: string;
}

interface LeadFeedRow {
  id: number;
  displayId: string;
  name: string;
  type: ActivityType;
  phone: string;
  email: string;
  address: string;
  zipcode: string;
  status: ActivityStatus;
  openedAt: string;
  createdAt: string;
  emailSubject: string;
  emailPreview: string;
}

interface EmailDraft {
  email: string;
  emailSubject: string;
  emailPreview: string;
}

interface ProspectRow extends Omit<LeadFeedRow, 'status' | 'type'> {
  type: string;
  status: ProspectStatus;
  updatedAt: string;
}

interface TableTooltip {
  text: string;
  x: number;
  y: number;
}

interface WorkspaceUser {
  id: number;
  username: string;
  name: string;
  email: string;
  role: UserRole;
  status: UserAccountStatus;
  modules: UserModule[];
}

@Component({
  selector: 'app-root',
  imports: [CommonModule, FormsModule],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  protected readonly auth = inject(AuthService);
  private readonly prospectsApi = inject(ProspectsService);
  protected readonly loginIdentifier = signal('');
  protected readonly loginPassword = signal('');
  protected readonly loginPasswordVisible = signal(false);
  protected readonly loginError = signal('');
  protected readonly loginLoading = signal(false);
  protected readonly activePage = signal<Page>('live-feed');
  protected readonly sidebarCollapsed = signal(false);
  protected readonly mobileMenuOpen = signal(false);
  protected readonly darkMode = signal(false);
  protected readonly filterOpen = signal(false);
  protected readonly activityFilter = signal<'All' | ActivityType>('All');
  protected readonly statusFilter = signal<'All' | ActivityStatus>('All');
  protected readonly prospectFilterOpen = signal(false);
  protected readonly prospectTypeFilter = signal<'All' | ActivityType>('All');
  protected readonly prospectStatusFilter = signal<'All' | ProspectStatus>('All');
  protected readonly currentPage = signal(1);
  protected readonly prospectCurrentPage = signal(1);
  protected readonly pageSize = 21;
  protected readonly toast = signal('');
  protected readonly emailNotifications = signal(true);
  protected readonly liveNotifications = signal(true);
  protected readonly selectedLead = signal<LeadFeedRow | ProspectRow | null>(null);
  protected readonly emailEditMode = signal(false);
  protected readonly emailDraftRecipient = signal('');
  protected readonly emailDraftSubject = signal('');
  protected readonly emailDraftBody = signal('');
  protected readonly tableTooltip = signal<TableTooltip | null>(null);
  protected readonly scraperTab = signal<ScraperTab>('single');
  protected readonly scraperZipCode = signal('');
  protected readonly scraperBusinessType = signal('All Types');
  protected readonly scraperFileName = signal('');
  protected readonly singleScrapeLoading = signal(false);
  protected readonly bulkScrapeLoading = signal(false);
  protected readonly scraperSchedule = signal('Daily at 6:00 AM');
  protected readonly scraperScheduledEnabled = signal(true);
  protected readonly scraperLeadCount = signal(0);
  private readonly scraperWebhookUrl =
    'https://ahadarain.app.n8n.cloud/webhook/2eef8654-808f-4ca3-be80-c9266a27a073';
  private readonly scraperFile = signal<File | null>(null);
  protected readonly currentUserRole = signal<UserRole>('Super Admin');
  protected readonly selectedManagedUser = signal<WorkspaceUser | null>(null);
  protected readonly userEditorRole = signal<UserRole>('Viewer');
  protected readonly userEditorStatus = signal<UserAccountStatus>('Active');
  protected readonly userEditorModules = signal<UserModule[]>([]);
  protected readonly workspaceUsers = signal<WorkspaceUser[]>([
    {
      id: 1,
      username: 'jdavis',
      name: 'James Davis',
      email: 'james@energycenter.com',
      role: 'Super Admin',
      status: 'Active',
      modules: ['Live Feed', 'Prospects', 'Scraper', 'Activity Logs', 'Settings'],
    },
    {
      id: 2,
      username: 'mpatel',
      name: 'Maya Patel',
      email: 'maya@energycenter.com',
      role: 'Manager',
      status: 'Active',
      modules: ['Live Feed', 'Prospects', 'Scraper', 'Activity Logs'],
    },
    {
      id: 3,
      username: 'dkim',
      name: 'Daniel Kim',
      email: 'daniel@energycenter.com',
      role: 'Agent',
      status: 'Suspended',
      modules: ['Live Feed', 'Prospects'],
    },
  ]);
  protected readonly availableUserRoles: UserRole[] = [
    'Super Admin',
    'Administrator',
    'Manager',
    'Agent',
    'Viewer',
  ];
  protected readonly availableUserStatuses: UserAccountStatus[] = [
    'Active',
    'Pending',
    'Suspended',
  ];
  protected readonly availableUserModules: UserModule[] = [
    'Live Feed',
    'Prospects',
    'Scraper',
    'Activity Logs',
    'Settings',
  ];
  private readonly prospectEmailOverrides = signal<Record<number, EmailDraft>>({});

  protected readonly scraperZipIsValid = computed(() => /^\d{5}$/.test(this.scraperZipCode()));

  protected readonly activities: Activity[] = [];
  protected readonly prospectRows = signal<ProspectRow[]>([]);
  protected readonly prospectTotalCount = signal(0);
  protected readonly prospectsLoading = signal(false);
  protected readonly prospectsError = signal('');
  protected readonly sendingProspectId = signal<number | null>(null);
  private readonly sendEmailWebhookUrl =
    'https://n8n.scalecarepros.com/webhook/SendEmail';

  protected readonly filteredActivities = computed(() => {
    return this.activities.filter((item) => {
      const activityMatches =
        this.activityFilter() === 'All' || item.activity === this.activityFilter();
      const statusMatches = this.statusFilter() === 'All' || item.status === this.statusFilter();
      return activityMatches && statusMatches;
    });
  });

  protected readonly totalPages = computed(() =>
    Math.max(1, Math.ceil(this.filteredActivities().length / this.pageSize)),
  );

  protected readonly paginatedLeadRows = computed(() => {
    const start = (this.currentPage() - 1) * this.pageSize;
    return this.filteredActivities()
      .slice(start, start + this.pageSize)
      .map((activity) => this.toLeadFeedRow(activity));
  });

  protected readonly pageNumbers = computed(() =>
    Array.from({ length: this.totalPages() }, (_, index) => index + 1),
  );

  protected readonly activeFilterCount = computed(
    () => Number(this.activityFilter() !== 'All') + Number(this.statusFilter() !== 'All'),
  );

  protected readonly displayedStart = computed(() =>
    this.filteredActivities().length ? (this.currentPage() - 1) * this.pageSize + 1 : 0,
  );

  protected readonly displayedEnd = computed(() =>
    Math.min(this.currentPage() * this.pageSize, this.filteredActivities().length),
  );

  protected readonly filteredProspectRows = computed(() => this.prospectRows());

  protected readonly activeProspectFilterCount = computed(
    () =>
      Number(this.prospectTypeFilter() !== 'All') + Number(this.prospectStatusFilter() !== 'All'),
  );

  protected readonly prospectTotalPages = computed(() =>
    Math.max(1, Math.ceil(this.prospectTotalCount() / this.pageSize)),
  );

  protected readonly paginatedProspectRows = computed(() => this.prospectRows());

  protected readonly prospectPageNumbers = computed(() =>
    Array.from({ length: this.prospectTotalPages() }, (_, index) => index + 1),
  );

  protected readonly prospectDisplayedStart = computed(() =>
    this.prospectRows().length ? (this.prospectCurrentPage() - 1) * this.pageSize + 1 : 0,
  );

  protected readonly prospectDisplayedEnd = computed(() =>
    Math.min(
      this.prospectDisplayedStart() + this.prospectRows().length - 1,
      this.prospectTotalCount(),
    ),
  );

  constructor() {
    const savedTheme = window.localStorage.getItem('energy-center-theme');
    const prefersDark = window.matchMedia?.('(prefers-color-scheme: dark)').matches;
    this.darkMode.set(savedTheme ? savedTheme === 'dark' : prefersDark);
    document.documentElement.classList.toggle('dark-theme', this.darkMode());
    void this.auth.restoreSession().then(() => {
      this.applyAuthenticatedRole(this.auth.user());
      if (this.auth.user()) void this.loadProspects();
    });
  }

  protected async login(): Promise<void> {
    if (!this.loginIdentifier().trim() || !this.loginPassword()) {
      this.loginError.set('Enter your username/email and password.');
      return;
    }

    this.loginLoading.set(true);
    this.loginError.set('');
    try {
      const user = await this.auth.login(this.loginIdentifier().trim(), this.loginPassword());
      this.applyAuthenticatedRole(user);
      await this.loadProspects();
      this.loginPassword.set('');
      this.loginPasswordVisible.set(false);
      this.navigateTo('live-feed');
    } catch (error) {
      this.loginError.set(error instanceof Error ? error.message : 'Login failed.');
    } finally {
      this.loginLoading.set(false);
    }
  }

  protected logout(): void {
    this.auth.logout();
    this.loginPassword.set('');
    this.loginPasswordVisible.set(false);
    this.activePage.set('live-feed');
    this.prospectRows.set([]);
    this.prospectTotalCount.set(0);
  }

  protected userInitials(): string {
    const name = this.auth.user()?.fullName || this.auth.user()?.username || 'User';
    return name.split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase();
  }

  private applyAuthenticatedRole(user: AuthUser | null): void {
    const role = user?.roles[0];
    const roleMap: Record<string, UserRole> = {
      super_admin: 'Super Admin',
      admin: 'Administrator',
      manager: 'Manager',
      agent: 'Agent',
      viewer: 'Viewer',
    };
    this.currentUserRole.set(roleMap[role ?? ''] ?? 'Viewer');
  }

  protected navigateTo(page: Page): void {
    this.activePage.set(page);
    this.mobileMenuOpen.set(false);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  protected toggleSidebar(): void {
    if (window.innerWidth <= 820) {
      this.mobileMenuOpen.update((value) => !value);
      return;
    }
    this.sidebarCollapsed.update((value) => !value);
  }

  protected toggleTheme(): void {
    this.darkMode.update((value) => !value);
    document.documentElement.classList.toggle('dark-theme', this.darkMode());
    window.localStorage.setItem('energy-center-theme', this.darkMode() ? 'dark' : 'light');
  }

  protected setScraperTab(tab: ScraperTab): void {
    this.scraperTab.set(tab);
  }

  protected updateScraperZipCode(value: string): void {
    this.scraperZipCode.set(value.replace(/\D/g, '').slice(0, 5));
  }

  protected async startSingleZipScrape(): Promise<void> {
    if (!this.scraperZipIsValid() || this.singleScrapeLoading()) return;

    this.singleScrapeLoading.set(true);
    try {
      await this.sendScraperWebhook({
        mode: 'single_zip',
        zipCode: this.scraperZipCode(),
        businessType: this.scraperBusinessType(),
        requestedAt: new Date().toISOString(),
      });
      this.showToast(`Scraping started for ZIP ${this.scraperZipCode()}`);
    } catch {
      this.showToast('Could not reach the n8n scraper webhook');
    } finally {
      this.singleScrapeLoading.set(false);
    }
  }

  protected selectScraperFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;

    if (!/\.(csv|xlsx)$/i.test(file.name)) {
      input.value = '';
      this.scraperFileName.set('');
      this.scraperFile.set(null);
      this.showToast('Choose a CSV or Excel (.xlsx) file');
      return;
    }

    this.scraperFileName.set(file.name);
    this.scraperFile.set(file);
  }

  protected async startBulkScrape(): Promise<void> {
    const file = this.scraperFile();
    if (!file || this.bulkScrapeLoading()) return;

    const payload = new FormData();
    payload.append('mode', 'bulk_import');
    payload.append('requestedAt', new Date().toISOString());
    payload.append('fileName', file.name);
    payload.append('file', file, file.name);

    this.bulkScrapeLoading.set(true);
    try {
      await this.sendScraperWebhook(payload);
      this.showToast(`${file.name} sent to the scraper`);
    } catch {
      this.showToast('Could not send the file to the n8n scraper webhook');
    } finally {
      this.bulkScrapeLoading.set(false);
    }
  }

  private async sendScraperWebhook(payload: Record<string, string> | FormData): Promise<void> {
    const isFormData = payload instanceof FormData;
    const response = await fetch(this.scraperWebhookUrl, {
      method: 'POST',
      headers: isFormData ? undefined : { 'Content-Type': 'application/json' },
      body: isFormData ? payload : JSON.stringify(payload),
    });

    if (!response.ok) {
      throw new Error(`n8n webhook returned HTTP ${response.status}`);
    }
  }

  protected toggleScheduledScraping(): void {
    this.scraperScheduledEnabled.update((enabled) => !enabled);
    this.showToast(`Automatic scraping ${this.scraperScheduledEnabled() ? 'enabled' : 'paused'}`);
  }

  protected runScheduledScrape(): void {
    this.showToast('Manual scraping job queued');
  }

  protected applyFilters(): void {
    this.currentPage.set(1);
    this.filterOpen.set(false);
  }

  protected toggleFilterPanel(): void {
    this.filterOpen.update((value) => !value);
  }

  protected toggleProspectFilterPanel(): void {
    this.prospectFilterOpen.update((value) => !value);
  }

  protected applyProspectFilters(): void {
    this.prospectCurrentPage.set(1);
    this.prospectFilterOpen.set(false);
    void this.loadProspects();
  }

  protected resetProspectFilters(): void {
    this.prospectTypeFilter.set('All');
    this.prospectStatusFilter.set('All');
    this.prospectCurrentPage.set(1);
    void this.loadProspects();
  }

  protected toggleEmailNotifications(): void {
    this.emailNotifications.update((value) => !value);
  }

  protected toggleLiveNotifications(): void {
    this.liveNotifications.update((value) => !value);
  }

  protected openUserEditor(user: WorkspaceUser): void {
    this.selectedManagedUser.set(user);
    this.userEditorRole.set(user.role);
    this.userEditorStatus.set(user.status);
    this.userEditorModules.set([...user.modules]);
  }

  protected closeUserEditor(): void {
    this.selectedManagedUser.set(null);
  }

  protected toggleUserModule(module: UserModule): void {
    this.userEditorModules.update((modules) =>
      modules.includes(module) ? modules.filter((item) => item !== module) : [...modules, module],
    );
  }

  protected saveUserSettings(): void {
    const selected = this.selectedManagedUser();
    if (!selected) return;
    this.workspaceUsers.update((users) =>
      users.map((user) =>
        user.id === selected.id
          ? {
            ...user,
            role: this.userEditorRole(),
            status: this.userEditorStatus(),
            modules: [...this.userEditorModules()],
          }
          : user,
      ),
    );
    this.closeUserEditor();
    this.showToast('User settings updated');
  }

  protected resetUserPassword(user: WorkspaceUser): void {
    this.showToast(`Password reset link prepared for ${user.email}`);
  }

  protected openAddUserForm(): void {
    this.showToast('Add user form will connect to the authentication API');
  }

  protected resetFilters(): void {
    this.activityFilter.set('All');
    this.statusFilter.set('All');
    this.currentPage.set(1);
  }

  protected goToPage(page: number): void {
    if (page >= 1 && page <= this.totalPages()) {
      this.currentPage.set(page);
    }
  }

  protected goToProspectPage(page: number): void {
    if (!this.prospectsLoading() && page >= 1 && page <= this.prospectTotalPages()) {
      this.prospectCurrentPage.set(page);
      void this.loadProspects();
    }
  }

  private async loadProspects(): Promise<void> {
    if (!this.auth.user()) return;

    this.prospectsLoading.set(true);
    this.prospectsError.set('');
    try {
      const result = await this.prospectsApi.getPage(
        this.prospectCurrentPage(),
        this.pageSize,
        this.prospectStatusFilter() === 'All' ? undefined : this.prospectStatusFilter(),
        this.prospectTypeFilter() === 'All' ? undefined : this.prospectTypeFilter(),
      );
      this.prospectRows.set(result.items.map((item) => this.mapProspect(item)));
      this.prospectTotalCount.set(result.totalCount);
    } catch {
      this.prospectRows.set([]);
      this.prospectTotalCount.set(0);
      this.prospectsError.set('Prospects could not be loaded. Check that the backend is running.');
    } finally {
      this.prospectsLoading.set(false);
    }
  }

  private mapProspect(prospect: ApiProspect): ProspectRow {
    return {
      id: prospect.id,
      displayId: prospect.displayId,
      name: prospect.name,
      type: prospect.type,
      phone: prospect.phone ?? '',
      email: prospect.email ?? '',
      address: prospect.address ?? '',
      zipcode: prospect.zipcode ?? '',
      status: prospect.status,
      openedAt: '',
      createdAt: this.formatDateTime(prospect.createdAt),
      updatedAt: this.formatDateTime(prospect.updatedAt),
      emailSubject: prospect.emailSubject ?? '',
      emailPreview: prospect.emailBody ?? '',
    };
  }

  private formatDateTime(value: string): string {
    return new Intl.DateTimeFormat('en-US', {
      month: 'short',
      day: '2-digit',
      year: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    }).format(new Date(value));
  }

  protected showTableTooltip(event: MouseEvent): void {
    const cell = (event.target as HTMLElement).closest<HTMLElement>('td[data-tooltip]');
    const text = cell?.dataset['tooltip']?.trim();
    if (!cell || !text) return;

    const bounds = cell.getBoundingClientRect();
    const x = Math.max(8, Math.min(bounds.left, window.innerWidth - 328));
    this.tableTooltip.set({ text, x, y: bounds.bottom + 6 });
  }

  protected hideTableTooltip(): void {
    this.tableTooltip.set(null);
  }

  protected exportLiveFeed(): void {
    const rows = this.filteredActivities().map((activity) => {
      const lead = this.toLeadFeedRow(activity);
      return [
        lead.displayId,
        lead.name,
        lead.type,
        lead.phone,
        lead.email,
        lead.address,
        lead.zipcode,
        lead.status,
        lead.openedAt,
        lead.createdAt,
      ];
    });

    this.downloadExcel(
      'energy-center-live-feed.xls',
      [
        'ID',
        'Name',
        'Type',
        'Phone',
        'Email',
        'Address',
        'Zipcode',
        'Status',
        'Open Date & Time',
        'Created Date & Time',
      ],
      rows,
      'Live Feed',
    );
    this.showToast(`${rows.length} Live Feed records exported to Excel`);
  }

  protected exportProspects(): void {
    const rows = this.filteredProspectRows().map((prospect) => [
      prospect.displayId,
      prospect.name,
      prospect.type,
      prospect.phone,
      prospect.email,
      prospect.address,
      prospect.zipcode,
      prospect.status,
      prospect.createdAt,
    ]);

    this.downloadExcel(
      'energy-center-prospects.xls',
      ['ID', 'Name', 'Type', 'Phone #', 'Email', 'Address', 'ZipCode', 'Status', 'Created Date'],
      rows,
      'All Prospects',
    );
    this.showToast(`${rows.length} prospect records exported to Excel`);
  }

  protected openEmailDetails(lead: LeadFeedRow | ProspectRow): void {
    this.hideTableTooltip();
    this.selectedLead.set(lead);
    this.emailEditMode.set(false);
    this.resetEmailDraft(lead);
  }

  protected async sendProspectToWebhook(prospect: ProspectRow): Promise<void> {
    if (prospect.status !== 'Queued' || this.sendingProspectId() !== null) return;

    this.sendingProspectId.set(prospect.id);
    try {
      const response = await fetch(this.sendEmailWebhookUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: prospect.id,
          displayId: prospect.displayId,
          name: prospect.name,
          type: prospect.type,
          phone: prospect.phone,
          email: prospect.email,
          address: prospect.address,
          zipcode: prospect.zipcode,
          status: prospect.status,
          createdAt: prospect.createdAt,
          updatedAt: prospect.updatedAt,
          emailSubject: prospect.emailSubject,
          emailBody: prospect.emailPreview,
        }),
      });

      if (!response.ok) throw new Error(`n8n webhook returned HTTP ${response.status}`);
      this.showToast(`${prospect.displayId} sent to the email workflow`);
    } catch {
      this.showToast('Could not send the prospect to the email workflow');
    } finally {
      this.sendingProspectId.set(null);
    }
  }

  protected startEmailEdit(): void {
    const lead = this.selectedLead();
    if (!lead || this.activePage() !== 'prospects') return;
    this.resetEmailDraft(lead);
    this.emailEditMode.set(true);
  }

  protected cancelEmailEdit(): void {
    const lead = this.selectedLead();
    if (lead) this.resetEmailDraft(lead);
    this.emailEditMode.set(false);
  }

  protected saveEditedEmail(): void {
    const lead = this.selectedLead();
    const email = this.emailDraftRecipient().trim();
    const emailSubject = this.emailDraftSubject().trim();
    const emailPreview = this.emailDraftBody().trim();

    if (!lead || !email || !emailSubject || !emailPreview) {
      this.showToast('Recipient, subject, and email body are required');
      return;
    }

    const update: EmailDraft = { email, emailSubject, emailPreview };
    this.prospectEmailOverrides.update((overrides) => ({
      ...overrides,
      [lead.id]: update,
    }));
    this.selectedLead.set({ ...lead, ...update });
    this.emailEditMode.set(false);
    this.showToast('Prospect email saved');
  }

  protected sendProspectEmail(): void {
    const lead = this.selectedLead();
    if (!lead || this.activePage() !== 'prospects') return;

    this.closeEmailDetails();
    this.showToast(`Email sent to ${lead.email}`);
  }

  protected closeEmailDetails(): void {
    this.selectedLead.set(null);
    this.emailEditMode.set(false);
  }

  private resetEmailDraft(lead: LeadFeedRow | ProspectRow): void {
    this.emailDraftRecipient.set(lead.email);
    this.emailDraftSubject.set(lead.emailSubject);
    this.emailDraftBody.set(lead.emailPreview);
  }

  private toLeadFeedRow(activity: Activity): LeadFeedRow {
    const zipcodes = ['85001', '77002', '92101', '33101', '10001', '60601', '80202', '98101'];
    const addresses = [
      '2400 West Sunrise Avenue, Phoenix, AZ',
      '815 Market Street, Houston, TX',
      '120 Harbor Drive, San Diego, CA',
      '445 Ocean Boulevard, Miami, FL',
      '91 Madison Avenue, New York, NY',
      '630 Lake Street, Chicago, IL',
      '1700 Blake Street, Denver, CO',
      '720 Pine Street, Seattle, WA',
    ];
    const createdDates = [
      'Aug 08, 2026 10:18 AM',
      'Aug 07, 2026 2:44 PM',
      'Aug 06, 2026 9:31 AM',
      'Aug 05, 2026 4:12 PM',
      'Aug 04, 2026 11:06 AM',
      'Aug 03, 2026 1:37 PM',
    ];
    const subjectByType: Record<ActivityType, string> = {
      'Email opened': `Energy savings opportunities for ${activity.company}`,
      Called: 'Following up on your Energy Center consultation',
      'Follow-up': 'Your custom energy assessment is ready',
      'New prospect': 'Welcome to Energy Center USA',
    };
    const email = `${activity.prospect.toLowerCase().replace(/\s+/g, '.')}@example.com`;

    return {
      id: activity.id,
      displayId: `EC-${1000 + activity.id}`,
      name: activity.prospect,
      type: activity.activity,
      phone: `+1 (555) ${String(200 + activity.id).padStart(3, '0')}-${String(1000 + activity.id).padStart(4, '0')}`,
      email,
      address: addresses[(activity.id - 1) % addresses.length],
      zipcode: zipcodes[(activity.id - 1) % zipcodes.length],
      status: activity.status,
      openedAt: activity.date,
      createdAt: createdDates[(activity.id - 1) % createdDates.length],
      emailSubject: subjectByType[activity.activity],
      emailPreview: `Hi ${activity.prospect.split(' ')[0]}, we identified new ways ${activity.company} can reduce energy costs and improve operational efficiency. This message includes your personalized recommendations and next steps.`,
    };
  }

  private downloadExcel(
    filename: string,
    headers: string[],
    rows: Array<Array<string | number>>,
    sheetName: string,
  ): void {
    const escapeCell = (value: string | number) =>
      String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    const headerHtml = headers.map((header) => `<th>${escapeCell(header)}</th>`).join('');
    const rowsHtml = rows
      .map((row) => `<tr>${row.map((value) => `<td>${escapeCell(value)}</td>`).join('')}</tr>`)
      .join('');
    const workbook = `<!doctype html><html xmlns:x="urn:schemas-microsoft-com:office:excel"><head><meta charset="utf-8"><title>${escapeCell(sheetName)}</title></head><body><table><thead><tr>${headerHtml}</tr></thead><tbody>${rowsHtml}</tbody></table></body></html>`;
    const blob = new Blob([workbook], { type: 'application/vnd.ms-excel;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  }

  protected showToast(message: string): void {
    this.toast.set(message);
    window.setTimeout(() => this.toast.set(''), 2600);
  }
}
