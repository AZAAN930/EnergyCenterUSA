import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ActivityLogsService } from './activity-logs.service';
import { App } from './app';
import { AuthService, AuthUser } from './auth.service';
import { LiveFeedService } from './live-feed.service';
import { ProspectsService } from './prospects.service';

const authenticatedUser: AuthUser = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'test@energycenter.com',
  username: 'test.user',
  fullName: 'Test User',
  roles: ['super_admin'],
  mustChangePassword: false,
};

const authMock = {
  user: signal<AuthUser | null>(authenticatedUser),
  checkingSession: signal(false),
  restoreSession: async () => undefined,
  login: async () => authenticatedUser,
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

describe('App', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [
        { provide: AuthService, useValue: authMock },
        { provide: LiveFeedService, useValue: liveFeedMock },
        { provide: ProspectsService, useValue: prospectsMock },
        { provide: ActivityLogsService, useValue: activityLogsMock },
      ],
    }).compileComponents();
  });

  it('should create the app', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance;
    expect(app).toBeTruthy();
  });

  it('should render the live feed KPIs', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    expect(compiled.querySelectorAll('.kpi-card').length).toBe(3);
    expect(compiled.querySelector('.kpi-card')?.textContent).toContain('Total Activity');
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

  it('should show Super Admin user management and edit user access', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;

    compiled.querySelector<HTMLButtonElement>('button[title=Settings]')?.click();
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
    expect(compiled.querySelectorAll('.user-management-table tbody tr').length).toBe(3);

    compiled.querySelector<HTMLButtonElement>('.user-row-actions button:first-child')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.user-editor-modal')?.textContent).toContain('Visible modules');
    expect(compiled.querySelectorAll('.module-permissions input').length).toBe(5);
  });
});
