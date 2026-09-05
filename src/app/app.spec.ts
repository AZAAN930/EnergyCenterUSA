import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';
import { ActivityLogsService } from './activity-logs.service';
import { App } from './app';
import { AuthService, AuthUser } from './auth.service';
import { BackgroundServicesService } from './background-services.service';
import { LiveFeedService } from './live-feed.service';
import { LeadPulseEvent, LeadPulseService } from './lead-pulse.service';
import { ApiProspect, ProspectsService } from './prospects.service';
import { WorkspaceUsersService } from './workspace-users.service';

const authenticatedUser: AuthUser = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'test@energycenter.com',
  username: 'test.user',
  fullName: 'Test User',
  roles: ['super_admin'],
  modules: ['live_feed', 'prospects', 'scraper', 'activity_logs', 'settings'],
  mustChangePassword: false,
};

const authMock = {
  user: signal<AuthUser | null>(authenticatedUser),
  checkingSession: signal(false),
  restoreSession: async () => undefined,
  login: async () => authenticatedUser,
  changePassword: async () => ({ ...authenticatedUser, mustChangePassword: false }),
  logout: () => undefined,
};

const prospectsMock = {
  getPage: async () => ({
    items: [
      {
        id: 123,
        displayId: 'EC-123',
        name: 'ScaleCarepros.com',
        type: 'Agency Founder',
        phone: '+923034561440',
        email: 'ajbhatti331@gmail.com',
        address: 'H#978/2L khyaban e Amin Lahore',
        zipcode: '440120',
        status: 'Queued' as const,
        createdAt: '2026-08-13T19:52:26.505843+00:00',
        updatedAt: '2026-08-13T19:52:26.505843+00:00',
      },
    ],
    totalCount: 1,
    page: 1,
    pageSize: 21,
  }),
};

const liveFeedMock = {
  getPage: async () => ({ items: [], totalCount: 0, page: 1, pageSize: 21 }),
};

const activityLogsMock = {
  getPage: async () => ({
    items: [
      {
        id: 1,
        eventType: 'prospect_status_changed',
        source: 'Prospects',
        prospectId: 123,
        prospectDisplayId: 'EC-123',
        prospectName: 'ScaleCarepros.com',
        oldStatus: 'Queued',
        newStatus: 'Email Sent',
        message: 'EC-123 changed status from Queued to Email Sent.',
        actor: 'Test User',
        createdAt: '2026-08-15T17:00:00Z',
      },
    ],
    totalCount: 1,
    page: 1,
    pageSize: 25,
  }),
  recordScraperRun: async () => undefined,
};

const workspaceUsersMock = {
  getAll: async () => [
    {
      id: 'fd5f20df-ef3c-4781-9095-d28b84968516',
      email: 'azaan@energycenter.com',
      username: 'Azan.bhatti',
      fullName: 'Azaan Bhatti',
      roles: ['super_admin'],
      modules: ['live_feed', 'prospects', 'scraper', 'activity_logs', 'settings'],
      isActive: true,
      isLocked: false,
      mustChangePassword: false,
      createdAt: '2026-08-01T00:00:00Z',
      lastLoginAt: '2026-08-15T00:00:00Z',
    },
  ],
  create: async () => {
    throw new Error('Not used in this test.');
  },
  update: async () => {
    throw new Error('Not used in this test.');
  },
  resetPassword: async () => ({ temporaryPassword: 'Temporary1!' }),
};

const backgroundServicesMock = {
  getConfiguration: async () => ({
    scraper: {
      code: 'scraper',
      name: 'Scraper Service',
      webhookUrl: 'https://automation.example.com/webhook/scraper',
      updatedAt: '2026-08-21T12:00:00Z',
    },
    sendEmail: {
      code: 'send_email',
      name: 'Send Email Service',
      webhookUrl: 'https://automation.example.com/webhook/send-email',
      updatedAt: '2026-08-21T12:00:00Z',
    },
  }),
  updateConfiguration: async () => backgroundServicesMock.getConfiguration(),
  dispatchScraper: async () => undefined,
  dispatchSendEmail: async () => undefined,
};

const prospectCreatedSubject = new Subject<LeadPulseEvent<ApiProspect>>();
const liveFeedChangedSubject = new Subject<LeadPulseEvent<never>>();
const leadPulseConnectedSubject = new Subject<void>();
const leadPulseMock = {
  prospectCreated$: prospectCreatedSubject.asObservable(),
  liveFeedChanged$: liveFeedChangedSubject.asObservable(),
  connected$: leadPulseConnectedSubject.asObservable(),
  start: async () => undefined,
  stop: async () => undefined,
};

describe('App', () => {
  beforeEach(async () => {
    authMock.user.set(authenticatedUser);
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [
        { provide: AuthService, useValue: authMock },
        { provide: LiveFeedService, useValue: liveFeedMock },
        { provide: ProspectsService, useValue: prospectsMock },
        { provide: ActivityLogsService, useValue: activityLogsMock },
        { provide: WorkspaceUsersService, useValue: workspaceUsersMock },
        { provide: BackgroundServicesService, useValue: backgroundServicesMock },
        { provide: LeadPulseService, useValue: leadPulseMock },
      ],
    }).compileComponents();
  });

  it('should create the app', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    expect(app).toBeTruthy();
  });

  it('should render the live feed without summary cards', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelector('.kpi-grid')).toBeNull();
    expect(compiled.querySelector('.live-activity-card .export-button')?.textContent).toContain(
      'Export Excel',
    );
  });

  it('should navigate between workspace tabs', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    const prospectsTab = compiled.querySelector<HTMLButtonElement>('button[title="Prospects"]');

    prospectsTab?.click();
    fixture.detectChanges();

    expect(compiled.querySelector('h2')?.textContent).toContain('All Prospects');

    compiled.querySelector<HTMLButtonElement>('button[title="Scraper"]')?.click();
    fixture.detectChanges();

    expect(compiled.querySelector('.scraper-workspace-card h2')?.textContent).toContain(
      'Scraper Workspace',
    );
    expect(compiled.querySelector('.scraper-workspace-card')).toBeTruthy();
  });

  it('should extract and deduplicate ZIP codes from a named spreadsheet column', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      extractZipCodes(rows: unknown[][]): string[];
    };

    expect(
      app.extractZipCodes([
        ['Utility', 'ZIP Code'],
        ['Duke Energy', 27513],
        ['Duke Energy', '02108'],
        ['Duke Energy', '27513-1234'],
        ['Duke Energy', 'Not a ZIP'],
      ]),
    ).toEqual(['27513', '02108']);
  });

  it('should render database activity in a table', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title="Activity Logs"]')?.click();
    await fixture.whenStable();
    fixture.detectChanges();

    const headers = Array.from(compiled.querySelectorAll('.activity-log-table th')).map((header) =>
      header.textContent?.trim(),
    );
    expect(headers).toEqual([
      'Date & Time',
      'Event',
      'Source',
      'Lead ID',
      'Lead Name',
      'Status Change',
      'Details',
      'Actor',
    ]);
    expect(compiled.querySelector('.activity-log-table tbody')?.textContent).toContain('EC-123');
    expect(compiled.querySelector('.activity-log-table tbody')?.textContent).toContain(
      'Email Sent',
    );
  });

  it('should keep Live Feed headers visible with no records', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    const headers = Array.from(compiled.querySelectorAll('.lead-feed-table th')).map((header) =>
      header.textContent?.trim(),
    );

    expect(headers).toEqual([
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
      'Call Now',
    ]);
    expect(compiled.querySelector('.lead-feed-table .empty-table')?.textContent).toContain(
      'No live feed records available.',
    );
    expect(compiled.querySelector('.lead-feed-table .call-now-button')).toBeFalsy();
  });

  it('should show Open and Created date ranges for Live Feed filtering', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('.filter-button')?.click();
    fixture.detectChanges();

    const filter = compiled.querySelector('#live-feed-date-filter');
    expect(filter?.textContent).toContain('OPEN DATE');
    expect(filter?.textContent).toContain('CREATED DATE');
    expect(filter?.querySelectorAll('input[type="date"]').length).toBe(4);
    expect(filter?.textContent).not.toContain('Activity type');
    expect(filter?.textContent).not.toContain('Status');
  });

  it('should offer ID, Name, and Zipcode search in Live Feed', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    const search = compiled.querySelector<HTMLElement>('.lead-search');
    const fields = Array.from(search?.querySelectorAll('button') ?? []).map((button) =>
      button.textContent?.trim(),
    );

    expect(fields).toEqual(['ID', 'Name', 'Zipcode']);
    expect(search?.querySelector('input')?.placeholder).toBe('Search by name...');

    search?.querySelectorAll<HTMLButtonElement>('button')[2]?.click();
    fixture.detectChanges();
    expect(search?.querySelector('input')?.placeholder).toBe('Search by zipcode...');
  });

  it('should map the Prospects API response into the table', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title="Prospects"]')?.click();
    fixture.detectChanges();

    const headers = Array.from(compiled.querySelectorAll('.prospects-table th')).map((header) =>
      header.textContent?.trim(),
    );
    expect(headers).toEqual([
      'ID',
      'Name',
      'Type',
      'Phone #',
      'Email',
      'Address',
      'ZipCode',
      'Status',
      'Created Date',
      'View',
    ]);
    const row = compiled.querySelector('.prospects-table tbody tr');
    expect(row?.textContent).toContain('EC-123');
    expect(row?.textContent).toContain('ScaleCarepros.com');
    expect(row?.textContent).toContain('Agency Founder');
    expect(row?.textContent).toContain('+923034561440');
    expect(row?.textContent).toContain('ajbhatti331@gmail.com');
    expect(row?.textContent).toContain('H#978/2L khyaban e Amin Lahore');
    expect(row?.textContent).toContain('440120');
    expect(row?.textContent).toContain('Queued');
    expect(compiled.querySelector('.prospects-table .prospect-send-button')).toBeTruthy();
    expect(compiled.querySelector('.pagination')?.textContent).toContain('of 1');
  });

  it('should show Created and Updated date ranges for Prospect filtering', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title="Prospects"]')?.click();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.filter-button')?.click();
    fixture.detectChanges();

    const filter = compiled.querySelector('#prospect-date-filter');
    expect(filter?.textContent).toContain('CREATED DATE');
    expect(filter?.textContent).toContain('UPDATED DATE');
    expect(filter?.querySelectorAll('input[type="date"]').length).toBe(4);
    expect(filter?.textContent).not.toContain('Status');
  });

  it('should offer ID, Name, and Zipcode search in Prospects', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title="Prospects"]')?.click();
    fixture.detectChanges();
    const search = compiled.querySelector<HTMLElement>('.lead-search');
    const fields = Array.from(search?.querySelectorAll('button') ?? []).map((button) =>
      button.textContent?.trim(),
    );

    expect(fields).toEqual(['ID', 'Name', 'Zipcode']);
    expect(search?.querySelector('input')?.placeholder).toBe('Search by name...');
  });

  it('should show real Super Admin users and edit user access', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title=Settings]')?.click();
    fixture.detectChanges();
    compiled.querySelectorAll<HTMLButtonElement>('.settings-tabs button')[3]?.click();
    await fixture.whenStable();
    fixture.detectChanges();

    const headers = Array.from(compiled.querySelectorAll('.user-management-table th')).map((item) =>
      item.textContent?.trim(),
    );
    expect(headers).toEqual([
      'User ID',
      'Username',
      'Email',
      'Role',
      'Status',
      'Module permissions',
      'Actions',
    ]);
    expect(compiled.querySelectorAll('.user-management-table tbody tr').length).toBe(1);
    expect(compiled.querySelector('.user-management-table tbody')?.textContent).toContain(
      'Azaan Bhatti',
    );
    expect(compiled.querySelector('.user-management-table tbody')?.textContent).toContain(
      'azaan@energycenter.com',
    );

    compiled.querySelector<HTMLButtonElement>('.user-row-actions button:first-child')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.user-editor-modal')?.textContent).toContain('Visible modules');
    expect(compiled.querySelectorAll('.module-permissions input').length).toBe(5);
  });

  it('should open the Add User form with role and module controls', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title=Settings]')?.click();
    fixture.detectChanges();
    compiled.querySelectorAll<HTMLButtonElement>('.settings-tabs button')[3]?.click();
    await fixture.whenStable();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.user-management-heading button')?.click();
    fixture.detectChanges();

    expect(compiled.querySelector('.add-user-modal')?.textContent).toContain('Add workspace user');
    expect(compiled.querySelectorAll('.add-user-modal input[type="text"]').length).toBe(2);
    expect(compiled.querySelectorAll('.add-user-modal .module-permissions input').length).toBe(5);
  });

  it('loads configurable webhooks in the Super Admin Background Services tab', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title=Settings]')?.click();
    fixture.detectChanges();
    compiled.querySelectorAll<HTMLButtonElement>('.settings-tabs button')[4]?.click();
    fixture.detectChanges();
    await fixture.whenStable();
    await Promise.resolve();
    await Promise.resolve();
    fixture.detectChanges();

    const state = fixture.componentInstance as unknown as {
      scraperWebhookDraft(): string;
      sendEmailWebhookDraft(): string;
      backgroundServicesError(): string;
    };
    const inputs = compiled.querySelectorAll<HTMLInputElement>('.background-service-item input');
    expect(inputs.length).toBe(2);
    expect(state.scraperWebhookDraft())
      .withContext(state.backgroundServicesError())
      .toBe('https://automation.example.com/webhook/scraper');
    expect(state.sendEmailWebhookDraft()).toBe(
      'https://automation.example.com/webhook/send-email',
    );
    expect(inputs[0].value).toBe(state.scraperWebhookDraft());
    expect(inputs[1].value).toBe(state.sendEmailWebhookDraft());
  });

  it('adds a real-time prospect notification to the notification bell', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    prospectCreatedSubject.next({
      eventId: 'prospect-created:456',
      eventType: 'ProspectCreated',
      occurredAt: '2026-08-21T22:00:00Z',
      recordId: 456,
      record: {
        id: 456,
        displayId: 'EC-456',
        name: 'Realtime Prospect',
        type: 'Utility',
        phone: null,
        email: null,
        address: null,
        zipcode: '90210',
        status: 'Queued',
        createdAt: '2026-08-21T22:00:00Z',
        updatedAt: '2026-08-21T22:00:00Z',
        emailSubject: null,
        emailBody: null,
      },
    });
    fixture.detectChanges();

    expect(compiled.querySelector('.notification-count')?.textContent).toContain('1');
    compiled.querySelector<HTMLButtonElement>('.notification-button')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.notification-panel')?.textContent).toContain(
      'New prospect created: EC-456 — Realtime Prospect',
    );
  });

  it('hides administrative Settings tabs from non-Super Admin users', async () => {
    authMock.user.set({
      ...authenticatedUser,
      roles: ['admin'],
      modules: ['settings'],
    });
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title=Settings]')?.click();
    fixture.detectChanges();

    const tabs = Array.from(compiled.querySelectorAll('.settings-tabs button')).map((button) =>
      button.textContent?.trim(),
    );
    expect(tabs).toEqual(['General', 'Notifications', 'Account']);
  });

  it('should hide workspace modules that are not assigned to the signed-in user', async () => {
    authMock.user.set({
      ...authenticatedUser,
      roles: ['agent'],
      modules: ['prospects'],
    });
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    expect(compiled.querySelector('button[title="Prospects"]')).toBeTruthy();
    expect(compiled.querySelector('button[title="Live Feed"]')).toBeFalsy();
    expect(compiled.querySelector('button[title="Scraper"]')).toBeFalsy();
    expect(compiled.querySelector('button[title="Activity Logs"]')).toBeFalsy();
    expect(compiled.querySelector('button[title="Settings"]')).toBeFalsy();
  });

  it('should require temporary-password users to change their password', async () => {
    authMock.user.set({ ...authenticatedUser, mustChangePassword: true });
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    expect(compiled.querySelector('.password-change-modal')?.textContent).toContain(
      'Change your temporary password',
    );
    expect(compiled.querySelectorAll('.password-change-modal input[type="password"]').length).toBe(3);
  });
});
