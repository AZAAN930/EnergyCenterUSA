import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { App } from './app';
import { AuthService, AuthUser } from './auth.service';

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

describe('App', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [{ provide: AuthService, useValue: authMock }],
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
  it('should open the selected lead email modal', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const compiled = fixture.nativeElement as HTMLElement;
    const liveHeaders = Array.from(compiled.querySelectorAll('.lead-feed-table th')).map((header) =>
      header.textContent?.trim(),
    );
    expect(liveHeaders).toContain('Address');
    expect(liveHeaders).toContain('Call Now');
    expect(compiled.querySelector<HTMLAnchorElement>('.call-now-button')?.href).toContain('tel:');

    const addressCell = compiled.querySelector<HTMLElement>('.lead-feed-table .address-cell');
    addressCell?.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
    fixture.detectChanges();
    expect(compiled.querySelector('.table-data-tooltip')?.textContent).toContain(
      '2400 West Sunrise Avenue',
    );

    const viewButton = compiled.querySelector<HTMLButtonElement>('.view-email-button');

    viewButton?.click();
    fixture.detectChanges();

    expect(compiled.querySelector('.email-modal')).toBeTruthy();
    expect(compiled.querySelector('.email-modal')?.textContent).toContain('Olivia Martin');
    expect(compiled.querySelector('.email-modal')?.textContent).toContain(
      'Energy savings opportunities',
    );
  });
  it('should paginate prospects and edit a prospect email', async () => {
    const fixture = TestBed.createComponent(App);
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
    expect(compiled.querySelector('.prospects-table-card .export-button')?.textContent).toContain(
      'Export Excel',
    );
    expect(compiled.querySelector('.prospects-toolbar .filter-button')?.textContent).toContain(
      'Filter',
    );
    expect(compiled.textContent).not.toContain('Add prospect');
    expect(compiled.querySelectorAll('.prospects-table tbody tr').length).toBe(21);

    compiled.querySelector<HTMLButtonElement>('.prospect-email-button')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.email-modal')?.textContent).toContain('Prospect email');
    expect(compiled.querySelector('.email-modal')?.textContent).toContain('Ready');

    compiled.querySelector<HTMLButtonElement>('.edit-email-button')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.email-editor')).toBeTruthy();

    const subjectInput = compiled.querySelector<HTMLInputElement>('input[name="subject"]');
    if (subjectInput) {
      subjectInput.value = 'Updated prospect energy proposal';
      subjectInput.dispatchEvent(new Event('input'));
    }
    await fixture.whenStable();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.save-email-button')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.email-modal')?.textContent).toContain(
      'Updated prospect energy proposal',
    );

    compiled.querySelector<HTMLButtonElement>('.modal-close')?.click();
    fixture.detectChanges();
    compiled.querySelector<HTMLButtonElement>('.prospect-email-button')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.email-modal')?.textContent).toContain(
      'Updated prospect energy proposal',
    );

    compiled.querySelector<HTMLButtonElement>('.send-email-button')?.click();
    fixture.detectChanges();
    expect(compiled.querySelector('.email-modal')).toBeFalsy();
    expect(compiled.querySelector('.toast')?.textContent).toContain('Email sent to');
    compiled.querySelector<HTMLButtonElement>('button[aria-label="Next prospects page"]')?.click();
    fixture.detectChanges();
    expect(compiled.querySelectorAll('.prospects-table tbody tr').length).toBe(3);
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
