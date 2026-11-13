import { signal } from '@angular/core';
import { fakeAsync, flushMicrotasks, TestBed, tick } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { Subject } from 'rxjs';
import { By } from '@angular/platform-browser';
import { ActivityLogsService } from './activity-logs.service';
import { App } from './app';
import { AuthService, AuthUser } from './auth.service';
import { BackgroundServicesService } from './background-services.service';
import { CampaignsService } from './campaigns.service';
import { DndEmailsService } from './dnd-emails.service';
import { LiveFeedService } from './live-feed.service';
import { LeadPulseEvent, LeadPulseService, LeadSearchJobProgressEvent } from './lead-pulse.service';
import { LeadChatRequestError, LeadChatService } from './lead-chat.service';
import { ApiProspect, ProspectOverviewResponse, ProspectsService } from './prospects.service';
import { OffersService } from './offers.service';
import { WorkspaceUsersService } from './workspace-users.service';
import {
  ActiveTenantContext,
  TenantCompanyOption,
  TenantContextService,
} from './tenant-context.service';
import { ProspectsTab } from './tabs/prospects/prospects';
import { AppNotification, NotificationsService } from './notifications.service';

const authenticatedUser: AuthUser = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'test@energycenter.com',
  username: 'test.user',
  fullName: 'Test User',
  roles: ['super_admin'],
  modules: ['live_feed', 'prospects', 'dnd', 'scraper', 'activity_logs', 'settings'],
  mustChangePassword: false,
};

const authMock = {
  user: signal<AuthUser | null>(authenticatedUser),
  checkingSession: signal(false),
  idleLocked: signal(false),
  restoreSession: async () => undefined,
  login: async () => authenticatedUser,
  changePassword: async () => ({ ...authenticatedUser, mustChangePassword: false }),
  completeTemporaryPassword: async () => ({ ...authenticatedUser, mustChangePassword: false }),
  logout: () => undefined,
};

const prospectsMock = {
  getPage: async (_page?: number, _pageSize?: number, _filters?: unknown) => ({
    items: [
      {
        id: 123,
        displayId: 'EC-123',
        name: 'ScaleCarepros.com',
        type: 'Agency Founder',
        phone: '+923034561440',
        email: 'ajbhatti331@gmail.com',
        address: 'H#978/2L khyaban e Amin Lahore',
        website: 'https://scalecarepros.com',
        zipcode: '440120',
        status: 'Queued' as const,
        createdAt: '2026-08-13T19:52:26.505843+00:00',
        updatedAt: '2026-08-13T19:52:26.505843+00:00',
      },
    ],
    totalCount: 1,
    availableTotalCount: 1,
    page: 1,
    pageSize: 21,
  }),
  getOverview: async (_filters?: unknown): Promise<ProspectOverviewResponse> => ({
    prospects: [
      {
        id: 123,
        name: 'ScaleCarepros.com',
        type: 'Agency Founder',
        zipcode: '440120',
        status: 'Queued' as const,
        createdAt: '2026-08-13T19:52:26.505843+00:00',
        updatedAt: '2026-08-13T19:52:26.505843+00:00',
      },
    ],
    activity: [],
    totalCount: 1,
    queuedCount: 1,
    sentCount: 0,
    openedCount: 0,
    campaignSentCount: 0,
    campaignOpenCount: 0,
    campaignReplyCount: 0,
    mapPoints: [],
    omittedCount: 1,
    categories: [],
    cities: [],
  }),
  sendEmail: async (id: number) => ({
    ...(await prospectsMock.getPage()).items[0],
    id,
    status: 'Email Sent' as const,
    updatedAt: '2026-08-15T17:00:00Z',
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

const notificationsMock = {
  getPage: async () => ({ items: [], unreadCount: 0, nextCursor: null }),
  markRead: async () => undefined,
  markAllRead: async () => undefined,
  dismissAll: async () => undefined,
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
      dailyProspectLimit: null,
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

const campaignsMock = {
  getAudienceOptions: async () => ({
    totalEligibleCount: 12,
    exclusions: { invalidEmailCount: 2, unsubscribedCount: 1, alreadyEnrolledCount: 3 },
    categories: [
      { name: 'Solar', eligibleCount: 7 },
      { name: 'Commercial', eligibleCount: 5 },
    ],
  }),
  previewAudience: async (_request?: unknown) => ({
    eligibleCount: 12,
    exclusions: { invalidEmailCount: 2, unsubscribedCount: 1, alreadyEnrolledCount: 3 },
    prospects: [
      {
        id: 123,
        displayId: 'EC-123',
        name: 'ScaleCarepros.com',
        type: 'Solar',
        email: 'ajbhatti331@gmail.com',
      },
    ],
  }),
};

const tenantContextMock = {
  current: signal<ActiveTenantContext>({
    companyId: '00000000-0000-0000-0000-000000000100',
    companyName: 'Energy Center USA',
    companySlug: 'energy-center-usa',
    userId: authenticatedUser.id,
    isSuperAdmin: true,
    role: null,
    permissions: [],
    modules: authenticatedUser.modules,
    logoDataUrl: null,
    theme: 'emerald',
  }),
  companies: signal([]),
  availableCompanies: signal<TenantCompanyOption[]>([]),
  initialize: async () => {
    const user = authMock.user() ?? authenticatedUser;
    const isSuperAdmin = user.roles.includes('super_admin');
    const role = isSuperAdmin
      ? null
      : user.roles.includes('admin')
        ? 'company_admin'
        : (user.roles[0] ?? 'viewer');
    const context = {
      ...tenantContextMock.current(),
      isSuperAdmin,
      role,
      modules: user.modules,
    };
    tenantContextMock.current.set(context);
    return context;
  },
  getCompanies: async () => [],
  switchCompany: jasmine.createSpy('switchCompany'),
  enterCompany: async () => tenantContextMock.current(),
  createCompany: async () => {
    throw new Error('Not used in this test.');
  },
  setCompanyStatus: async () => undefined,
  clear: () => undefined,
};

const prospectCreatedSubject = new Subject<LeadPulseEvent<ApiProspect>>();
const prospectUpdatedSubject = new Subject<LeadPulseEvent<ApiProspect>>();
const notificationCreatedSubject = new Subject<LeadPulseEvent<AppNotification>>();
const liveFeedChangedSubject = new Subject<LeadPulseEvent<never>>();
const leadPulseConnectedSubject = new Subject<void>();
const leadSearchJobProgressSubject = new Subject<LeadSearchJobProgressEvent>();
const leadPulseMock = {
  prospectCreated$: prospectCreatedSubject.asObservable(),
  prospectUpdated$: prospectUpdatedSubject.asObservable(),
  notificationCreated$: notificationCreatedSubject.asObservable(),
  liveFeedChanged$: liveFeedChangedSubject.asObservable(),
  connected$: leadPulseConnectedSubject.asObservable(),
  jobProgress$: leadSearchJobProgressSubject.asObservable(),
  inboxChanged$: new Subject<{eventId:string;mailboxId:string}>().asObservable(),
  start: async () => undefined,
  stop: async () => undefined,
};

const leadChatMock = {
  sendMessage: jasmine.createSpy('sendMessage'),
  getConversation: jasmine.createSpy('getConversation'),
  getJob: jasmine.createSpy('getJob'),
  cancelJob: jasmine.createSpy('cancelJob'),
  getQuota: jasmine.createSpy('getQuota'),
};

const recoveredConversation = (overrides: Record<string, unknown> = {}) => ({
  conversationId: 'conversation-recovered',
  state: 'collecting',
  messages: [
    { role: 'user', content: 'Find plumbers in Columbus' },
    { role: 'assistant', content: 'How many leads should I find?' },
  ],
  missingFields: ['target_leads'],
  structuredRequest: null,
  jobId: null,
  createdAt: '2026-09-07T08:00:00Z',
  updatedAt: '2026-09-07T08:01:00Z',
  expiresAt: '2026-09-08T08:00:00Z',
  isExpired: false,
  ...overrides,
});

const recoveredJob = (overrides: Record<string, unknown> = {}) => ({
  jobId: 'job-recovered',
  status: 'running',
  targetLeads: 20,
  verifiedLeads: 14,
  reservedLeads: 10,
  deliveredLeads: 7,
  serperRequests: 3,
  currentZip: '43215',
  totalZips: 3,
  exhaustedZips: 1,
  failureSummary: null,
  createdAt: '2026-09-07T08:00:00Z',
  startedAt: '2026-09-07T08:01:00Z',
  updatedAt: '2026-09-07T08:02:00Z',
  completedAt: null,
  ...overrides,
});

describe('App', () => {
  beforeEach(async () => {
    authMock.user.set(authenticatedUser);
    window.sessionStorage.clear();
    window.history.replaceState({}, '', '/');
    tenantContextMock.availableCompanies.set([]);
    tenantContextMock.switchCompany.calls.reset();
    tenantContextMock.switchCompany.and.resolveTo(tenantContextMock.current());
    leadChatMock.sendMessage.calls.reset();
    leadChatMock.getConversation.calls.reset();
    leadChatMock.getJob.calls.reset();
    leadChatMock.cancelJob.calls.reset();
    leadChatMock.getQuota.calls.reset();
    leadChatMock.getQuota.and.resolveTo({
      dailyLimit: 100,
      usedToday: 28,
      reserved: 12,
      remaining: 60,
    });
    leadChatMock.sendMessage.and.resolveTo({
      conversationId: 'conversation-1',
      state: 'collecting',
      assistantMessage: 'How many leads should I find?',
      missingFields: ['target_leads'],
      structuredRequest: null,
      jobId: null,
    });
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [
        provideHttpClient(),
        { provide: AuthService, useValue: authMock },
        { provide: LiveFeedService, useValue: liveFeedMock },
        { provide: ProspectsService, useValue: prospectsMock },
        { provide: DndEmailsService, useValue: {} },
        { provide: OffersService, useValue: {} },
        { provide: ActivityLogsService, useValue: activityLogsMock },
        { provide: NotificationsService, useValue: notificationsMock },
        { provide: WorkspaceUsersService, useValue: workspaceUsersMock },
        { provide: TenantContextService, useValue: tenantContextMock },
        { provide: BackgroundServicesService, useValue: backgroundServicesMock },
        { provide: CampaignsService, useValue: campaignsMock },
        { provide: LeadPulseService, useValue: leadPulseMock },
        { provide: LeadChatService, useValue: leadChatMock },
      ],
    }).compileComponents();
  });

  it('should create the app', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    expect(app).toBeTruthy();
  });

  it('does not render a branded workspace before the signed-in company theme is ready', fakeAsync(() => {
    const companyContext = { ...tenantContextMock.current(), theme: 'ocean' as const };
    let finishTenantLoad!: (context: ActiveTenantContext) => void;
    const tenantLoad = new Promise<ActiveTenantContext>((resolve) => finishTenantLoad = resolve);
    (tenantContextMock.current as unknown as { set(value: ActiveTenantContext | null): void }).set(null);
    spyOn(tenantContextMock, 'initialize').and.returnValue(tenantLoad);

    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('.auth-loading')).toBeTruthy();
    expect(fixture.nativeElement.querySelector('.app-shell')).toBeNull();

    tenantContextMock.current.set(companyContext);
    finishTenantLoad(companyContext);
    flushMicrotasks();
    fixture.detectChanges();

    expect(document.documentElement.dataset['agencyTheme']).toBe('ocean');
    expect(fixture.nativeElement.querySelector('.auth-loading')).toBeNull();
    expect(fixture.nativeElement.querySelector('.app-shell')).toBeTruthy();

    fixture.destroy();
    tenantContextMock.current.set({ ...companyContext, theme: 'emerald' });
    document.documentElement.dataset['agencyTheme'] = 'emerald';
  }));

  it('shows recovery actions when workspace initialization fails', fakeAsync(() => {
    const companyContext = tenantContextMock.current();
    tenantContextMock.current.set(null as unknown as ActiveTenantContext);
    spyOn(tenantContextMock, 'initialize').and.rejectWith(
      new Error('Your workspace took too long to respond. Please try again.'),
    );

    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    flushMicrotasks();
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('.auth-loading')).toBeNull();
    expect(fixture.nativeElement.textContent).toContain('We couldn’t load your workspace');
    expect(fixture.nativeElement.textContent).toContain('Try again');
    expect(fixture.nativeElement.textContent).toContain('Sign out');

    fixture.destroy();
    tenantContextMock.current.set(companyContext);
  }));

  it('lets a Super Admin switch companies from the sidebar and reloads the workspace', fakeAsync(() => {
    const nextCompanyId = '00000000-0000-0000-0000-000000000200';
    tenantContextMock.availableCompanies.set([
      {
        id: tenantContextMock.current().companyId,
        name: tenantContextMock.current().companyName,
        slug: tenantContextMock.current().companySlug,
        role: null,
      },
      { id: nextCompanyId, name: 'Pulse North', slug: 'pulse-north', role: null },
    ]);
    tenantContextMock.switchCompany.and.callFake(async (companyId: string) => ({
      ...tenantContextMock.current(),
      companyId,
      companyName: companyId === nextCompanyId ? 'Pulse North' : 'Energy Center USA',
    }));

    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    flushMicrotasks();
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    const trigger = compiled.querySelector<HTMLButtonElement>('.company-switcher-trigger');

    expect(trigger).toBeTruthy();
    trigger?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.company-switcher-menu')?.textContent).toContain('Pulse North');

    const app = fixture.componentInstance as unknown as {
      switchCompanyFromSidebar(companyId: string): Promise<void>;
      reloadWorkspace(): void;
    };
    const reload = spyOn(app, 'reloadWorkspace');
    void app.switchCompanyFromSidebar(nextCompanyId);
    flushMicrotasks();

    expect(tenantContextMock.switchCompany).toHaveBeenCalledOnceWith(nextCompanyId);
    expect(reload).toHaveBeenCalled();
    fixture.destroy();
  }));

  it('exposes the agency palette to overlays mounted under body', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const overlay = document.createElement('div');
    document.body.appendChild(overlay);
    document.documentElement.dataset['agencyTheme'] = 'ocean';

    try {
      expect(getComputedStyle(document.documentElement).getPropertyValue('--green').trim()).toBe('#0891b2');
      expect(getComputedStyle(overlay).getPropertyValue('--green').trim()).toBe('#0891b2');
    } finally {
      overlay.remove();
      document.documentElement.dataset['agencyTheme'] = 'emerald';
    }
  });

  it('applies one selected range to the complete overview response', async () => {
    const overviewResponse: ProspectOverviewResponse = {
      prospects: [
        {
          id: 7,
          name: 'Filtered prospect',
          type: 'Plumber',
          zipcode: '43215',
          status: 'Email Sent',
          createdAt: '2026-10-01T12:00:00Z',
          updatedAt: '2026-10-02T12:00:00Z',
        },
      ],
      activity: [{ date: '2026-10-01', prospects: 1, sent: 1, opened: 0 }],
      totalCount: 1,
      queuedCount: 0,
      sentCount: 1,
      openedCount: 0,
      campaignSentCount: 0,
      campaignOpenCount: 0,
      campaignReplyCount: 0,
      mapPoints: [
        {
          id: 7,
          name: 'Filtered prospect',
          type: 'Plumber',
          address: null,
          website: null,
          zipcode: '43215',
          status: 'Email Sent',
          latitude: 39.96,
          longitude: -82.99,
        },
      ],
      omittedCount: 0,
      categories: [{ label: 'Plumber', value: 1 }],
      cities: [{ label: 'Columbus, OH', value: 1 }],
    };
    const getOverview = spyOn(prospectsMock, 'getOverview').and.resolveTo(overviewResponse);
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      activePage: { set(value: string): void };
      selectOverviewRange(value: string): void;
      overviewTotal(): number;
      overviewSent(): number;
      overviewActivityMax(): number;
      overviewProspects(): unknown[];
      overviewMapPoints(): unknown[];
    };

    // Keep this request-path regression test independent of Leaflet's browser mock.
    app.activePage.set('prospects');
    fixture.detectChanges();
    await fixture.whenStable();
    getOverview.calls.reset();

    app.selectOverviewRange('7');
    await fixture.whenStable();

    expect(getOverview).toHaveBeenCalledTimes(1);
    const filters = getOverview.calls.mostRecent().args[0] as {
      createdFrom: string;
      createdTo: string;
    };
    const from = new Date(`${filters.createdFrom}T00:00:00`);
    const to = new Date(`${filters.createdTo}T00:00:00`);
    expect(Math.round((to.getTime() - from.getTime()) / 86_400_000) + 1).toBe(7);
    expect(app.overviewTotal()).toBe(1);
    expect(app.overviewSent()).toBe(1);
    expect(app.overviewActivityMax()).toBe(4);
    expect(app.overviewProspects().length).toBe(1);
    expect(app.overviewMapPoints().length).toBe(1);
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

    compiled.querySelector<HTMLButtonElement>('button[title="Prospect Finder"]')?.click();
    fixture.detectChanges();

    expect(document.documentElement.classList.contains('scraper-viewport-locked')).toBeTrue();
    expect(document.body.classList.contains('scraper-viewport-locked')).toBeTrue();

    expect(compiled.querySelector('section[aria-label="Prospect Finder"]')).toBeTruthy();
    expect(compiled.querySelector('.scraper-workspace-card')).toBeTruthy();
    expect(compiled.querySelector('.scraper-tabs')?.textContent).toContain('AI Lead Search');
    expect(compiled.querySelector('.scraper-tabs')?.textContent).not.toContain('Single ZIP');
  });

  it('should show the current daily prospect capacity', fakeAsync(() => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    flushMicrotasks();

    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLButtonElement>('button[title="Prospect Finder"]')
      ?.click();
    fixture.detectChanges();
    flushMicrotasks();
    fixture.detectChanges();

    const quota = (fixture.nativeElement as HTMLElement).querySelector('.usage-panel');
    expect(quota?.textContent).toContain('60 left');
    expect(quota?.textContent).toContain('28 delivered');
    expect(quota?.textContent).toContain('12 reserved');
    expect((fixture.nativeElement as HTMLElement).querySelector('.lead-quota')).toBeNull();
  }));

  it('should reconcile prospects from the backend when opening the Prospects page', async () => {
    const getPage = spyOn(prospectsMock, 'getPage').and.callThrough();
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    getPage.calls.reset();

    (fixture.nativeElement as HTMLElement)
      .querySelector<HTMLButtonElement>('button[title="Prospects"]')
      ?.click();
    await fixture.whenStable();

    expect(getPage).toHaveBeenCalled();
  });

  it('restores the campaigns page after a refresh', () => {
    window.sessionStorage.setItem('ecusa-active-page', 'campaigns');

    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as { activePage(): string };

    expect(app.activePage()).toBe('campaigns');
    fixture.destroy();
  });

  it('restores URL-backed page and subtab state after a refresh', () => {
    window.history.replaceState({}, '', '/?page=settings&settings=mailboxes');

    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      activePage(): string;
      settingsTab(): string;
    };

    expect(app.activePage()).toBe('settings');
    expect(app.settingsTab()).toBe('mailboxes');
    fixture.destroy();
  });

  it('exports every page using the selected prospect KPI and company theme', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    const component = fixture.componentInstance as any;
    const sample = (await prospectsMock.getPage()).items[0];
    const getPage = spyOn(prospectsMock, 'getPage').and.callFake(async (page = 1) => ({
      items: page === 1 ? [sample] : [{ ...sample, id: 124, displayId: 'EC-124' }],
      totalCount: 2,
      availableTotalCount: 2,
      page,
      pageSize: 1000,
      followUpNeededCount: 0,
      noResponseCount: 2,
      engagedOpenedCount: 2,
      repliesToHandleCount: 0,
    }));
    const downloadExcel = spyOn<any>(component, 'downloadProspectsExcel').and.resolveTo();
    component.activeProspectKpi.set('opened');

    await component.exportProspects();

    expect(getPage.calls.count()).toBe(2);
    expect(getPage.calls.argsFor(0)).toEqual([1, 1000, jasmine.objectContaining({ kpi: 'opened' })]);
    expect(getPage.calls.argsFor(1)).toEqual([2, 1000, jasmine.objectContaining({ kpi: 'opened' })]);
    expect(downloadExcel).toHaveBeenCalledWith(
      'Pulse-opened-prospects.xlsx',
      jasmine.any(Array),
      jasmine.any(Array),
      'Opened Prospects',
      jasmine.objectContaining({ colors: jasmine.any(Array) }),
    );
    const exportArguments = downloadExcel.calls.mostRecent().args as [
      string, string[], unknown[][], string, { colors: string[] },
    ];
    expect(exportArguments[2].length).toBe(2);
    expect(exportArguments[1]).not.toContain('ID');
    expect(exportArguments[2][0][0]).toBe(sample.name);
    expect(exportArguments[4].colors.length).toBe(3);
  });

  it('shows a user-friendly message when prospect export fails', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    const component = fixture.componentInstance as any;
    spyOn<any>(component, 'downloadProspectsExcel').and.rejectWith(
      new TypeError('d is not a constructor'),
    );
    const showToast = spyOn<any>(component, 'showToast');

    await component.exportProspects();

    expect(showToast).toHaveBeenCalledWith('Prospects could not be exported. Please try again.');
    expect(component.prospectsExporting()).toBeFalse();
  });

  it('clears the selected prospect KPI and returns to all prospects', () => {
    const fixture = TestBed.createComponent(App);
    const component = fixture.componentInstance as any;
    const loadProspects = spyOn<any>(component, 'loadProspects');
    component.activeProspectKpi.set('queued');
    component.prospectCurrentPage.set(3);

    component.clearProspectKpi();

    expect(component.activeProspectKpi()).toBeNull();
    expect(component.prospectCurrentPage()).toBe(1);
    expect(loadProspects).toHaveBeenCalledTimes(1);
  });

  it('should prevent concurrent lead-chat submissions and reuse the conversation ID', async () => {
    let resolveFirst!: (value: unknown) => void;
    leadChatMock.sendMessage.and.returnValue(
      new Promise((resolve) => {
        resolveFirst = resolve;
      }),
    );
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      sendLeadChatMessage(message: string): void;
    };

    app.sendLeadChatMessage('Find plumbers in Columbus');
    app.sendLeadChatMessage('This must not send');
    expect(leadChatMock.sendMessage).toHaveBeenCalledTimes(1);
    fixture.detectChanges();
    const pendingConversation = fixture.nativeElement as HTMLElement;
    expect(
      pendingConversation.querySelector('[aria-label="Lead search conversation"]')?.textContent,
    ).toContain('Find plumbers in Columbus');
    expect(pendingConversation.querySelector('.lead-ai-typing')).toBeTruthy();
    expect(pendingConversation.textContent).not.toContain('Understanding your request');

    const firstRequest = leadChatMock.sendMessage.calls.mostRecent().args[0];
    resolveFirst({
      conversationId: 'conversation-42',
      state: 'collecting',
      assistantMessage: 'How many?',
      missingFields: ['target_leads'],
      structuredRequest: null,
      jobId: null,
    });
    await fixture.whenStable();
    leadChatMock.sendMessage.and.resolveTo({
      conversationId: 'conversation-42',
      state: 'collecting',
      assistantMessage: 'Anything else?',
      missingFields: [],
      structuredRequest: null,
      jobId: null,
    });
    app.sendLeadChatMessage('20');
    await fixture.whenStable();

    const secondRequest = leadChatMock.sendMessage.calls.mostRecent().args[0];
    expect(firstRequest.clientMessageId).not.toBe(secondRequest.clientMessageId);
    expect(secondRequest.conversationId).toBe('conversation-42');
  });

  it('should reuse the failed client message ID on retry', async () => {
    leadChatMock.sendMessage.and.rejectWith(
      new LeadChatRequestError('The lead service timed out.', 504, true),
    );
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      sendLeadChatMessage(message: string): void;
      retryLeadChatMessage(): void;
    };

    app.sendLeadChatMessage('Find 15 restaurants in 43215');
    await fixture.whenStable();
    const failedRequest = leadChatMock.sendMessage.calls.mostRecent().args[0];
    leadChatMock.sendMessage.and.resolveTo({
      conversationId: 'conversation-1',
      state: 'collecting',
      assistantMessage: 'Got it.',
      missingFields: [],
      structuredRequest: null,
      jobId: null,
    });
    app.retryLeadChatMessage();
    await fixture.whenStable();

    expect(leadChatMock.sendMessage.calls.mostRecent().args[0].clientMessageId).toBe(
      failedRequest.clientMessageId,
    );
  });

  it('should show a scannable search brief with the existing confirmation actions', async () => {
    leadChatMock.sendMessage.and.resolveTo({
      conversationId: 'conversation-1',
      state: 'awaiting_confirmation',
      assistantMessage: 'Ready to search.',
      missingFields: [],
      structuredRequest: {
        targetLeads: 20,
        zipCodes: ['43215'],
        location: 'Columbus, OH',
        businessTypes: ['HVAC'],
        exclusions: ['large chains'],
      },
      jobId: null,
    });
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      sendLeadChatMessage(message: string): void;
    };
    app.sendLeadChatMessage('Find HVAC leads');
    await fixture.whenStable();
    fixture.detectChanges();
    const confirmation = fixture.nativeElement as HTMLElement;
    expect(confirmation.textContent).toContain('Ready to search.');
    expect(confirmation.querySelector('.lead-search-brief')?.textContent).toContain('20 prospects');
    expect(confirmation.querySelector('.lead-search-brief')?.textContent).toContain('Columbus, OH');
    expect(confirmation.querySelector('.lead-search-brief')?.textContent).toContain('HVAC');
    expect(confirmation.querySelector('.lead-confirmation-actions')?.textContent).toContain(
      'Adjust request',
    );
    expect(confirmation.querySelector('.lead-confirmation-actions')?.textContent).toContain(
      'Start search',
    );

    leadChatMock.sendMessage.and.resolveTo({
      conversationId: 'conversation-1',
      state: 'job_created',
      assistantMessage: 'Request confirmed. Job 4724a5e7-1065-4d4d-89fc-d6304c639778 was created.',
      missingFields: [],
      structuredRequest: null,
      jobId: 'job-1',
    });
    app.sendLeadChatMessage('Start');
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.lead-task')?.textContent).toContain(
      'Discovering businesses',
    );
    expect(
      fixture.nativeElement.querySelector('[aria-label="Lead search conversation"]')?.textContent,
    ).toContain('Start');
    expect(fixture.nativeElement.textContent).not.toContain('Request confirmed. Job');
    expect(fixture.nativeElement.textContent).toContain(
      'live updates appear in the conversation above',
    );
    expect(fixture.nativeElement.querySelector('#lead-chat-composer')).toBeNull();
  });

  it('should persist successful conversation and job identifiers only after POST succeeds', async () => {
    leadChatMock.sendMessage.and.resolveTo({
      conversationId: 'conversation-saved',
      state: 'job_created',
      assistantMessage: 'Started.',
      missingFields: [],
      structuredRequest: null,
      jobId: 'job-saved',
    });
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      sendLeadChatMessage(message: string): void;
    };
    app.sendLeadChatMessage('Start');
    await fixture.whenStable();
    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBe('conversation-saved');
    expect(sessionStorage.getItem('ecusa-lead-chat-job-id')).toBe('job-saved');
  });

  it('should restore collecting messages without sending another POST and return to AI Lead Search', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');
    leadChatMock.getConversation.and.resolveTo(recoveredConversation());
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      leadChatMessages(): unknown[];
      leadChatState(): string;
      activePage(): string;
      scraperTab(): string;
    };
    await app.restoreLeadChatSession();
    expect(app.leadChatMessages().length).toBe(2);
    expect(app.leadChatState()).toBe('collecting');
    expect(app.activePage()).toBe('scraper');
    expect(app.scraperTab()).toBe('single');
    expect(leadChatMock.sendMessage).not.toHaveBeenCalled();
  });

  it('should show conversation recovery immediately without flashing the fresh view', fakeAsync(() => {
    let resolveConversation!: (conversation: ReturnType<typeof recoveredConversation>) => void;
    const pendingConversation = new Promise<ReturnType<typeof recoveredConversation>>((resolve) => {
      resolveConversation = resolve;
    });
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');
    sessionStorage.setItem('ecusa-active-page', 'scraper');
    leadChatMock.getConversation.and.returnValue(pendingConversation);
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      activePage(): string;
      scraperTab(): string;
    };
    fixture.detectChanges();
    flushMicrotasks();
    fixture.detectChanges();

    expect(app.activePage()).toBe('scraper');
    expect(app.scraperTab()).toBe('single');
    expect(fixture.nativeElement.textContent).toContain('Loading conversation…');
    expect(fixture.nativeElement.textContent).not.toContain(
      'Include a location, business category, target count, or exclusions to begin.',
    );

    resolveConversation(recoveredConversation());
    flushMicrotasks();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Find plumbers in Columbus');
  }));

  it('should restore a conversation without leaving the tab that was refreshed', fakeAsync(() => {
    sessionStorage.setItem('ecusa-active-page', 'prospects');
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');
    leadChatMock.getConversation.and.resolveTo(recoveredConversation());

    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as { activePage(): string };
    fixture.detectChanges();
    flushMicrotasks();
    fixture.detectChanges();

    expect(app.activePage()).toBe('prospects');
    expect(fixture.nativeElement.querySelector('.prospects-table')).toBeTruthy();
    expect(leadChatMock.getConversation).toHaveBeenCalledWith('conversation-recovered');
  }));

  it('should clear saved conversation recovery after an invalid login session', fakeAsync(() => {
    authMock.user.set(null);
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'previous-user');

    TestBed.createComponent(App);
    flushMicrotasks();

    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBeNull();
    expect(leadChatMock.getConversation).not.toHaveBeenCalled();
  }));

  it('should clear saved conversation recovery when Prospect Finder access was removed', fakeAsync(() => {
    authMock.user.set({
      ...authenticatedUser,
      modules: ['live_feed', 'prospects'],
    });
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');

    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as { activePage(): string };
    flushMicrotasks();

    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBeNull();
    expect(leadChatMock.getConversation).not.toHaveBeenCalled();
    expect(app.activePage()).toBe('live-feed');
  }));

  it('should restore awaiting confirmation with the authoritative search plan', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');
    leadChatMock.getConversation.and.resolveTo(
      recoveredConversation({
        state: 'awaiting_confirmation',
        missingFields: [],
        structuredRequest: {
          targetLeads: 20,
          zipCodes: ['43215'],
          location: 'Columbus, OH',
          businessTypes: ['HVAC'],
          exclusions: [],
        },
      }),
    );
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      leadChatState(): string;
      leadChatStructuredRequest(): { targetLeads: number };
    };
    await app.restoreLeadChatSession();
    expect(app.leadChatState()).toBe('awaiting_confirmation');
    expect(app.leadChatStructuredRequest().targetLeads).toBe(20);
  });

  it('should restore a running job with truthful counters and a locked composer', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');
    leadChatMock.getConversation.and.resolveTo(
      recoveredConversation({ state: 'job_created', jobId: 'job-recovered' }),
    );
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      leadChatState(): string;
      leadChatComposerLocked(): boolean;
      leadChatJob(): { deliveredLeads: number };
    };
    await app.restoreLeadChatSession();
    expect(app.leadChatState()).toBe('job_created');
    expect(app.leadChatComposerLocked()).toBeTrue();
    expect(app.leadChatJob().deliveredLeads).toBe(7);
  });

  for (const status of ['completed', 'partially_completed', 'failed', 'cancelled']) {
    it(`should restore the ${status} terminal job state`, async () => {
      const fixture = TestBed.createComponent(App);
      await fixture.whenStable();
      sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
      leadChatMock.getJob.and.resolveTo(recoveredJob({ status }));
      const app = fixture.componentInstance as unknown as {
        restoreLeadChatSession(): Promise<void>;
        leadChatState(): string;
        leadChatComposerLocked(): boolean;
      };
      await app.restoreLeadChatSession();
      expect(app.leadChatState()).toBe(status);
      expect(app.leadChatComposerLocked()).toBe(
        !['completed', 'partially_completed'].includes(status),
      );
    });
  }

  for (const status of ['running', 'pending']) {
    it(`should show Cancel for a ${status} job`, async () => {
      const fixture = TestBed.createComponent(App);
      sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
      leadChatMock.getJob.and.resolveTo(recoveredJob({ status }));
      const app = fixture.componentInstance as unknown as {
        restoreLeadChatSession(): Promise<void>;
      };
      await app.restoreLeadChatSession();
      fixture.detectChanges();
      expect(fixture.nativeElement.querySelector('.lead-task')?.textContent).toContain('Cancel');
    });
  }

  for (const status of ['completed', 'partially_completed', 'failed', 'cancelled']) {
    it(`should hide Cancel Search for the ${status} terminal state`, async () => {
      const fixture = TestBed.createComponent(App);
      sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
      leadChatMock.getJob.and.resolveTo(recoveredJob({ status }));
      const app = fixture.componentInstance as unknown as {
        restoreLeadChatSession(): Promise<void>;
      };
      await app.restoreLeadChatSession();
      fixture.detectChanges();
      expect(fixture.nativeElement.textContent).not.toContain('Cancel this search?');
      expect(fixture.nativeElement.querySelector('.lead-task')?.textContent).not.toContain(
        'Cancel',
      );
    });
  }

  it('should require confirmation before cancelling a search', async () => {
    const fixture = TestBed.createComponent(App);
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    const app = fixture.componentInstance as unknown as { restoreLeadChatSession(): Promise<void> };
    await app.restoreLeadChatSession();
    fixture.detectChanges();
    const cancelButton = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>('button'),
    ).find((button) => button.textContent?.trim() === 'Cancel') as HTMLButtonElement;
    cancelButton.click();
    fixture.detectChanges();
    expect(leadChatMock.cancelJob).not.toHaveBeenCalled();
    expect(fixture.nativeElement.textContent).toContain('Cancel this search?');
  });

  it('should prevent a double cancel submission while cancellation is in progress', async () => {
    let resolveCancel!: (value: unknown) => void;
    leadChatMock.cancelJob.and.returnValue(
      new Promise((resolve) => {
        resolveCancel = resolve;
      }),
    );
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      requestLeadSearchCancellation(): void;
      confirmLeadSearchCancellation(): void;
    };
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    await app.restoreLeadChatSession();
    app.requestLeadSearchCancellation();
    app.confirmLeadSearchCancellation();
    app.confirmLeadSearchCancellation();
    expect(leadChatMock.cancelJob).toHaveBeenCalledOnceWith('job-recovered');
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Cancelling...');
    resolveCancel(recoveredJob({ status: 'cancelled' }));
    await fixture.whenStable();
  });

  it('should apply the authoritative cancelled snapshot and returned counters', async () => {
    leadChatMock.cancelJob.and.resolveTo(
      recoveredJob({
        status: 'cancelled',
        verifiedLeads: 16,
        reservedLeads: 11,
        deliveredLeads: 9,
      }),
    );
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      requestLeadSearchCancellation(): void;
      confirmLeadSearchCancellation(): void;
      leadChatState(): string;
    };
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    await app.restoreLeadChatSession();
    app.requestLeadSearchCancellation();
    app.confirmLeadSearchCancellation();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(app.leadChatState()).toBe('cancelled');
    const terminalText = fixture.nativeElement.querySelector('.lead-terminal')?.textContent;
    expect(terminalText).toContain('Search cancelled');
    expect(terminalText).toContain('16');
    expect(terminalText).toContain('11');
    expect(terminalText).toContain('9');
    expect(terminalText).toContain('20');
  });

  it('should resync once after a 409 and preserve the actual terminal state', async () => {
    leadChatMock.cancelJob.and.rejectWith(new LeadChatRequestError('Conflict.', 409, false));
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      requestLeadSearchCancellation(): void;
      confirmLeadSearchCancellation(): void;
      leadChatState(): string;
    };
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    await app.restoreLeadChatSession();
    leadChatMock.getJob.calls.reset();
    leadChatMock.getJob.and.resolveTo(recoveredJob({ status: 'completed', deliveredLeads: 20 }));
    app.requestLeadSearchCancellation();
    app.confirmLeadSearchCancellation();
    await fixture.whenStable();
    expect(leadChatMock.getJob).toHaveBeenCalledOnceWith('job-recovered');
    expect(app.leadChatState()).toBe('completed');
  });

  it('should keep current state and IDs after a transient cancel failure, then retry', async () => {
    leadChatMock.cancelJob.and.rejectWith(new LeadChatRequestError('Unavailable.', 503, true));
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      requestLeadSearchCancellation(): void;
      confirmLeadSearchCancellation(): void;
      retryLeadSearchCancellation(): void;
      leadChatState(): string;
      leadChatCancelError(): string;
    };
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    await app.restoreLeadChatSession();
    app.requestLeadSearchCancellation();
    app.confirmLeadSearchCancellation();
    await fixture.whenStable();
    expect(app.leadChatState()).toBe('job_created');
    expect(app.leadChatCancelError()).toBe('Could not cancel the search.');
    expect(sessionStorage.getItem('ecusa-lead-chat-job-id')).toBe('job-recovered');
    leadChatMock.cancelJob.and.resolveTo(recoveredJob({ status: 'cancelled' }));
    app.retryLeadSearchCancellation();
    await fixture.whenStable();
    expect(leadChatMock.cancelJob).toHaveBeenCalledTimes(2);
    expect(app.leadChatState()).toBe('cancelled');
  });

  it('should show an ownership-safe recovery message when cancellation returns 404', async () => {
    leadChatMock.cancelJob.and.rejectWith(new LeadChatRequestError('Not found.', 404, false));
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      requestLeadSearchCancellation(): void;
      confirmLeadSearchCancellation(): void;
      leadChatCancelError(): string;
    };
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    await app.restoreLeadChatSession();
    app.requestLeadSearchCancellation();
    app.confirmLeadSearchCancellation();
    await fixture.whenStable();
    expect(app.leadChatCancelError()).toContain('could not be found');
    expect(sessionStorage.getItem('ecusa-lead-chat-job-id')).toBe('job-recovered');
  });

  it('should keep a SignalR cancelled event compatible with the terminal state', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      leadChatState(): string;
    };
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    await app.restoreLeadChatSession();
    leadSearchJobProgressSubject.next({
      ...recoveredJob({ status: 'cancelled' }),
      eventId: 'progress-cancelled',
      eventType: 'LeadSearchJobProgress',
      occurredAt: '2026-09-07T08:05:00Z',
    } as LeadSearchJobProgressEvent);
    expect(app.leadChatState()).toBe('cancelled');

    leadSearchJobProgressSubject.next({
      ...recoveredJob({ status: 'running' }),
      eventId: 'stale-progress-running',
      eventType: 'LeadSearchJobProgress',
      occurredAt: '2026-09-07T08:04:00Z',
    } as LeadSearchJobProgressEvent);
    expect(app.leadChatState()).toBe('cancelled');
  });

  it('should confirm before New Lead Search clears restored IDs', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      newLeadSearch(): void;
      leadChatState(): string;
    };
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getConversation.and.resolveTo(
      recoveredConversation({ state: 'job_created', jobId: 'job-recovered' }),
    );
    leadChatMock.getJob.and.resolveTo(recoveredJob({ status: 'cancelled' }));
    await app.restoreLeadChatSession();
    fixture.detectChanges();
    expect(app.leadChatState()).toBe('cancelled');
    expect(sessionStorage.getItem('ecusa-lead-chat-job-id')).toBe('job-recovered');
    const headerAction = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>(
        '.scraper-workspace-header button',
      ),
    ).find((button) => button.textContent?.includes('New Lead Search'));
    expect(headerAction).toBeTruthy();
    headerAction?.click();
    fixture.detectChanges();
    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBe(
      'conversation-recovered',
    );
    const confirmAction = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>('button'),
    ).find((button) => button.textContent?.includes('Start new search'));
    expect(confirmAction).toBeTruthy();
    confirmAction?.click();
    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBeNull();
    expect(sessionStorage.getItem('ecusa-lead-chat-job-id')).toBeNull();
  });

  it('should lock an expired conversation until New Lead Search clears its IDs', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');
    leadChatMock.getConversation.and.resolveTo(recoveredConversation({ isExpired: true }));
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      newLeadSearch(): void;
      leadChatState(): string;
      leadChatComposerLocked(): boolean;
    };
    await app.restoreLeadChatSession();
    expect(app.leadChatState()).toBe('expired');
    expect(app.leadChatComposerLocked()).toBeTrue();
    app.newLeadSearch();
    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBeNull();
  });

  it('should clear stale recovery IDs on an ownership-safe 404', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'stale');
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'stale-job');
    leadChatMock.getConversation.and.rejectWith(new LeadChatRequestError('Not found.', 404, false));
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      leadChatState(): string;
    };
    await app.restoreLeadChatSession();
    expect(app.leadChatState()).toBe('fresh');
    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBeNull();
    expect(sessionStorage.getItem('ecusa-lead-chat-job-id')).toBeNull();
  });

  it('should preserve IDs and allow the same GET recovery to retry after transient failure', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'conversation-recovered');
    leadChatMock.getConversation.and.rejectWith(
      new LeadChatRequestError('Unavailable.', 503, true),
    );
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      leadChatRecoveryError(): string;
    };
    await app.restoreLeadChatSession();
    expect(app.leadChatRecoveryError()).toBe('Could not restore your lead search.');
    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBe(
      'conversation-recovered',
    );
    leadChatMock.getConversation.and.resolveTo(recoveredConversation());
    await app.restoreLeadChatSession();
    expect(leadChatMock.getConversation).toHaveBeenCalledTimes(2);
    expect(leadChatMock.sendMessage).not.toHaveBeenCalled();
  });

  it('should clear user-specific recovery identifiers on logout', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-conversation-id', 'previous-user');
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'previous-job');
    const app = fixture.componentInstance as unknown as { logout(): void };
    app.logout();
    expect(sessionStorage.getItem('ecusa-lead-chat-conversation-id')).toBeNull();
    expect(sessionStorage.getItem('ecusa-lead-chat-job-id')).toBeNull();
  });

  it('should update only the currently displayed job from real-time progress', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      leadChatJob(): { deliveredLeads: number };
    };
    await app.restoreLeadChatSession();
    leadSearchJobProgressSubject.next({
      ...recoveredJob({ deliveredLeads: 12 }),
      eventId: 'progress-1',
      eventType: 'LeadSearchJobProgress',
      occurredAt: '2026-09-07T08:03:00Z',
    } as LeadSearchJobProgressEvent);
    expect(app.leadChatJob().deliveredLeads).toBe(12);

    leadSearchJobProgressSubject.next({
      ...recoveredJob({ jobId: 'another-job', deliveredLeads: 19 }),
      eventId: 'progress-2',
      eventType: 'LeadSearchJobProgress',
      occurredAt: '2026-09-07T08:04:00Z',
    } as LeadSearchJobProgressEvent);
    expect(app.leadChatJob().deliveredLeads).toBe(12);
  });

  for (const status of ['completed', 'partially_completed', 'failed']) {
    it(`should transition to ${status} from a real-time job event`, async () => {
      const fixture = TestBed.createComponent(App);
      await fixture.whenStable();
      sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
      leadChatMock.getJob.and.resolveTo(recoveredJob());
      const app = fixture.componentInstance as unknown as {
        restoreLeadChatSession(): Promise<void>;
        leadChatState(): string;
      };
      await app.restoreLeadChatSession();
      leadSearchJobProgressSubject.next({
        ...recoveredJob({ status }),
        eventId: `progress-${status}`,
        eventType: 'LeadSearchJobProgress',
        occurredAt: '2026-09-07T08:05:00Z',
      } as LeadSearchJobProgressEvent);
      expect(app.leadChatState()).toBe(status);
    });
  }

  it('should perform one authoritative job GET when SignalR reconnects', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    const app = fixture.componentInstance as unknown as { restoreLeadChatSession(): Promise<void> };
    await app.restoreLeadChatSession();
    leadChatMock.getJob.calls.reset();
    leadPulseConnectedSubject.next();
    await fixture.whenStable();
    expect(leadChatMock.getJob).toHaveBeenCalledOnceWith('job-recovered');
  });

  it('should refresh an active job through polling when no SignalR event arrives', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(recoveredJob());
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
      pollCurrentLeadChatJob(): Promise<void>;
      leadChatJob(): { deliveredLeads: number };
    };
    await app.restoreLeadChatSession();

    leadChatMock.getJob.and.resolveTo(recoveredJob({ deliveredLeads: 9 }));
    await app.pollCurrentLeadChatJob();

    expect(app.leadChatJob().deliveredLeads).toBe(9);
    expect(leadChatMock.getJob).toHaveBeenCalledWith('job-recovered');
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
      'Website',
      'Address',
      'ZIP code',
      'Status',
      'Created Date',
      'Action',
    ]);
    const row = compiled.querySelector('.prospects-table tbody tr');
    expect(row?.textContent).toContain('EC-123');
    expect(row?.textContent).toContain('ScaleCarepros.com');
    expect(row?.textContent).toContain('Agency Founder');
    expect(row?.textContent).toContain('+923034561440');
    expect(row?.textContent).toContain('ajbhatti331@gmail.com');
    expect(row?.textContent).toContain('Visit website');
    expect(compiled.querySelector<HTMLAnchorElement>('.prospects-table .website-link')?.href).toBe(
      'https://scalecarepros.com/',
    );
    expect(row?.textContent).toContain('H#978/2L khyaban e Amin Lahore');
    expect(row?.textContent).toContain('440120');
    expect(row?.textContent).toContain('Queued');
    expect(compiled.querySelector('.prospects-table .prospect-send-button')).toBeTruthy();
    expect(compiled.querySelector('.pagination')?.textContent).toContain('of 1');
  });

  it('opens the campaign wizard and previews an audience without preselecting table rows', async () => {
    const previewAudience = spyOn(campaignsMock, 'previewAudience').and.callThrough();
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title="Prospects"]')?.click();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.campaign-hub-trigger')?.click();
    await fixture.whenStable();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.campaign-manager-new')?.click();
    await fixture.whenStable();
    fixture.detectChanges();

    const wizard = compiled.querySelector('.campaign-wizard');
    expect(wizard?.textContent).toContain('Who should receive this campaign?');
    expect(wizard?.textContent).toContain('12 eligible prospects');
    expect(wizard?.textContent).toContain('Solar');

    wizard?.querySelector<HTMLButtonElement>('.campaign-audience-nav button')?.click();
    fixture.detectChanges();
    wizard?.querySelector<HTMLButtonElement>('.campaign-primary-action')?.click();
    await fixture.whenStable();
    fixture.detectChanges();

    expect(previewAudience).toHaveBeenCalledWith({ audienceType: 'all_eligible' });
    expect(compiled.querySelector('.campaign-wizard')?.textContent).toContain(
      'Review your audience',
    );
    expect(compiled.querySelector('.campaign-wizard')?.textContent).toContain('ScaleCarepros.com');
  });

  it('selects campaign recipients across pages and supports production page sizes', async () => {
    spyOn(campaignsMock, 'previewAudience').and.resolveTo({
      eligibleCount: 45,
      exclusions: { invalidEmailCount: 0, unsubscribedCount: 0, alreadyEnrolledCount: 0 },
      prospects: Array.from({ length: 45 }, (_, index) => ({
        id: index + 1,
        displayId: `EC-${index + 1}`,
        name: `Prospect ${String(index + 1).padStart(2, '0')}`,
        type: index % 2 ? 'Commercial' : 'Solar',
        email: `prospect${index + 1}@example.com`,
      })),
    });
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title="Prospects"]')?.click();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.campaign-hub-trigger')?.click();
    await fixture.whenStable();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.campaign-manager-new')?.click();
    await fixture.whenStable();
    fixture.detectChanges();

    const prospectsTab = fixture.debugElement.query(By.directive(ProspectsTab)).componentInstance as any;
    expect(prospectsTab.campaignRecipientPageSize()).toBe(20);
    expect(prospectsTab.campaignVisibleRecipients().length).toBe(20);
    expect(prospectsTab.campaignRecipientPageCount()).toBe(3);

    prospectsTab.toggleAllCampaignRecipients();
    expect(prospectsTab.campaignSelectedProspects().length).toBe(45);
    expect(prospectsTab.campaignRecipientAllSelected()).toBeTrue();

    prospectsTab.setCampaignRecipientPage(3);
    expect(prospectsTab.campaignVisibleRecipients().length).toBe(5);
    prospectsTab.toggleCampaignRecipient(prospectsTab.campaignVisibleRecipients()[0]);
    expect(prospectsTab.campaignSelectedProspects().length).toBe(44);
    expect(prospectsTab.campaignRecipientSelectionPartial()).toBeTrue();

    prospectsTab.setCampaignRecipientPageSize(50);
    expect(prospectsTab.campaignRecipientPage()).toBe(1);
    expect(prospectsTab.campaignVisibleRecipients().length).toBe(45);
    expect(prospectsTab.campaignSelectedProspects().length).toBe(44);
  });

  it('uses one wide multi-select search for a custom campaign audience', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title="Prospects"]')?.click();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.campaign-hub-trigger')?.click();
    await fixture.whenStable();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.campaign-manager-new')?.click();
    await fixture.whenStable();
    fixture.detectChanges();

    const customCard = Array.from(compiled.querySelectorAll<HTMLElement>('.campaign-audience-card'))
      .find((card) => card.textContent?.includes('Build a custom audience'));
    customCard?.querySelector<HTMLButtonElement>('.campaign-card-chevron-btn')?.click();
    fixture.detectChanges();

    const filters = customCard?.querySelector('.campaign-custom-filters');
    expect(filters?.querySelector('.campaign-prospect-picker input[type="search"]')).toBeTruthy();
    expect(filters?.textContent).toContain('Search prospects');
    expect(filters?.textContent).not.toContain('Status');
    expect(filters?.textContent).not.toContain('Search field');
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
    expect(state.sendEmailWebhookDraft()).toBe('https://automation.example.com/webhook/send-email');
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
    notificationCreatedSubject.next({
      eventId: 'notification:1',
      eventType: 'NotificationCreated',
      occurredAt: '2026-08-21T22:00:00Z',
      recordId: 1,
      record: {
        id: 1,
        kind: 'prospect_created',
        title: 'New prospect',
        message: 'New prospect created: EC-456 — Realtime Prospect',
        prospectId: 456,
        campaignId: null,
        createdAt: '2026-08-21T22:00:00Z',
        read: false,
      },
    });
    fixture.detectChanges();

    expect(compiled.querySelector('.notification-count')?.textContent).toContain('1');
    compiled.querySelector<HTMLButtonElement>('.notification-button')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.notification-panel')?.textContent).toContain(
      'New prospect created: EC-456 — Realtime Prospect',
    );

    compiled.querySelector<HTMLButtonElement>('.notification-item-actions button')?.click();
    fixture.detectChanges();

    expect(compiled.querySelector('.notification-panel')).toBeFalsy();
    expect(compiled.querySelector('.toast')?.textContent).toContain(
      'New prospect created: EC-456 — Realtime Prospect',
    );
    expect(compiled.querySelector('.notification-count')).toBeFalsy();
  });

  it('should release a search prospect, notification, activity, and progress together', async () => {
    const fixture = TestBed.createComponent(App);
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'job-recovered');
    leadChatMock.getJob.and.resolveTo(
      recoveredJob({
        deliveredLeads: 0,
        reservedLeads: 1,
        verifiedLeads: 1,
      }),
    );
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
    };
    await app.restoreLeadChatSession();
    fixture.detectChanges();

    prospectCreatedSubject.next({
      eventId: 'prospect-created:456',
      eventType: 'ProspectCreated',
      occurredAt: '2026-09-07T08:03:00Z',
      recordId: 456,
      jobId: 'job-recovered',
      record: {
        id: 456,
        displayId: 'EC-456',
        name: 'Synchronized Prospect',
        type: 'HVAC',
        phone: null,
        email: null,
        address: null,
        zipcode: '43215',
        status: 'Queued',
        createdAt: '2026-09-07T08:03:00Z',
        updatedAt: '2026-09-07T08:03:00Z',
        emailSubject: null,
        emailBody: null,
        sourceJobId: 'job-recovered',
      },
    });
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).not.toContain('Synchronized Prospect');
    expect(fixture.nativeElement.querySelector('.lead-task__progress')?.textContent).toContain(
      '0 of 20',
    );

    leadSearchJobProgressSubject.next({
      ...recoveredJob({ deliveredLeads: 1, reservedLeads: 1, verifiedLeads: 1 }),
      eventId: 'progress-synchronized-1',
      eventType: 'LeadSearchJobProgress',
      occurredAt: '2026-09-07T08:03:01Z',
    } as LeadSearchJobProgressEvent);
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('Added Synchronized Prospect');
    expect(fixture.nativeElement.querySelector('.lead-task__progress')?.textContent).toContain(
      '1 of 20',
    );
    expect(fixture.nativeElement.querySelector('.notification-count')?.textContent).toContain('1');
  });

  it('should keep progress authoritative when prospect correlation is unavailable', async () => {
    const fixture = TestBed.createComponent(App);
    sessionStorage.setItem('ecusa-lead-chat-job-id', 'legacy-job');
    leadChatMock.getJob.and.resolveTo(
      recoveredJob({
        jobId: 'legacy-job',
        targetLeads: 15,
        deliveredLeads: 3,
        reservedLeads: 3,
        verifiedLeads: 3,
      }),
    );
    const app = fixture.componentInstance as unknown as {
      restoreLeadChatSession(): Promise<void>;
    };

    await app.restoreLeadChatSession();
    fixture.detectChanges();

    const progress = fixture.nativeElement.querySelector('.lead-task__progress');
    expect(progress?.textContent).toContain('3 of 15 prospects');
    expect(progress?.getAttribute('aria-valuenow')).toBe('3');
  });

  it('counts new prospects in the sidebar and highlights them for two seconds after opening', fakeAsync(() => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    flushMicrotasks();
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    prospectCreatedSubject.next({
      eventId: 'prospect-created:123',
      eventType: 'ProspectCreated',
      occurredAt: '2026-08-21T22:00:00Z',
      recordId: 123,
      record: {
        id: 123,
        displayId: 'EC-123',
        name: 'ScaleCarepros.com',
        type: 'Agency Founder',
        phone: '+923034561440',
        email: 'ajbhatti331@gmail.com',
        address: 'Lahore',
        zipcode: '440120',
        status: 'Queued',
        createdAt: '2026-08-21T22:00:00Z',
        updatedAt: '2026-08-21T22:00:00Z',
        emailSubject: null,
        emailBody: null,
      },
    });
    flushMicrotasks();
    fixture.detectChanges();

    expect(compiled.querySelector('.prospect-nav-count')?.textContent?.trim()).toBe('1');
    compiled.querySelector<HTMLButtonElement>('button[title="Prospects"]')?.click();
    flushMicrotasks();
    fixture.detectChanges();
    expect(compiled.querySelector('.prospects-table tbody tr')?.classList).toContain(
      'new-prospect-row',
    );

    tick(2_000);
    fixture.detectChanges();
    expect(compiled.querySelector('.prospect-nav-count')).toBeNull();
    expect(compiled.querySelector('.prospects-table tbody tr')?.classList).not.toContain(
      'new-prospect-row',
    );
    fixture.destroy();
  }));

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
    expect(compiled.querySelector('button[title="Prospect Finder"]')).toBeFalsy();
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
    expect(compiled.querySelectorAll('.password-change-modal input[type="password"]').length).toBe(2);
    expect(compiled.querySelectorAll('.password-change-modal .password-input-wrap button').length).toBe(2);
  });
});
