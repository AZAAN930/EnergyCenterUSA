import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { CampaignsService } from '../../campaigns.service';
import { ConnectedMailboxesService } from '../../mailboxes.service';
import { ProspectsService } from '../../prospects.service';
import { TenantContextService } from '../../tenant-context.service';
import { ProspectsTab } from './prospects';

describe('ProspectsTab campaign audience filters', () => {
  let component: any;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [ProspectsTab],
      providers: [
        { provide: CampaignsService, useValue: {} },
        { provide: ConnectedMailboxesService, useValue: {} },
        { provide: ProspectsService, useValue: {} },
        { provide: TenantContextService, useValue: { current: signal(null) } },
      ],
    }).compileComponents();

    component = TestBed.createComponent(ProspectsTab).componentInstance as any;
    component.campaignAudienceOptions.set({
      totalEligibleCount: 4,
      exclusions: { invalidEmailCount: 0, unsubscribedCount: 0, alreadyEnrolledCount: 0 },
      categories: [
        { name: 'Solar', eligibleCount: 2 },
        { name: 'HVAC', eligibleCount: 1 },
        { name: 'Roofing', eligibleCount: 1 },
      ],
      batches: [
        {
          id: 'batch-a',
          name: 'Solar + HVAC · Pittsburgh + Newark · Oct 11, 2026',
          createdAt: '2026-10-11T00:00:00Z',
          status: 'completed',
          eligibleCount: 2,
          totalCount: 3,
          categories: ['Solar', 'HVAC'],
          zipCodes: ['15213', '07102'],
        },
        {
          id: 'batch-b',
          name: 'Solar · Newark · Oct 10, 2026',
          createdAt: '2026-10-10T00:00:00Z',
          status: 'completed',
          eligibleCount: 1,
          totalCount: 1,
          categories: ['Solar'],
          zipCodes: ['07102'],
        },
      ],
    });
    component.campaignRecipientPreview.set({
      eligibleCount: 4,
      exclusions: { invalidEmailCount: 0, unsubscribedCount: 0, alreadyEnrolledCount: 0 },
      prospects: [
        {
          id: 1,
          displayId: 'EC-1',
          name: 'Solar Pittsburgh',
          type: 'Solar',
          email: 'solar-pgh@example.com',
          address: '1 Main St, Pittsburgh, PA 15213',
          status: 'Queued',
          sourceJobId: 'batch-a',
        },
        {
          id: 2,
          displayId: 'EC-2',
          name: 'HVAC Newark',
          type: 'HVAC',
          email: 'hvac-newark@example.com',
          address: '2 Main St, Newark, NJ 07102',
          status: 'Queued',
          sourceJobId: 'batch-a',
        },
        {
          id: 3,
          displayId: 'EC-3',
          name: 'Solar Newark',
          type: 'Solar',
          email: 'solar-newark@example.com',
          address: '3 Main St, Newark, NJ 07102',
          status: 'Queued',
          sourceJobId: 'batch-b',
        },
        {
          id: 4,
          displayId: 'EC-4',
          name: 'Roofing Newark',
          type: 'Roofing',
          email: 'roofing-newark@example.com',
          address: '4 Main St, Newark, NJ 07102',
          status: 'Queued',
          sourceJobId: null,
        },
      ],
    });
  });

  it('combines multiple categories and locations with selected Prospect Finder batches', () => {
    component.campaignRecipientCategories.set(['Solar', 'HVAC']);
    component.campaignRecipientLocations.set(['Pittsburgh, PA 15213', 'Newark, NJ 07102']);
    component.campaignRecipientBatchIds.set(['batch-a']);

    expect(component.campaignFilteredRecipients().map((lead: { id: number }) => lead.id))
      .toEqual([2, 1]);
  });

  it('adds every currently matching batch lead without mixing in other batches', () => {
    component.campaignRecipientCategories.set(['Solar', 'HVAC']);
    component.campaignRecipientBatchIds.set(['batch-a']);

    component.toggleAllCampaignRecipients();

    expect(component.campaignSelectedProspects().map((lead: { id: number }) => lead.id).sort())
      .toEqual([1, 2]);
    expect(component.campaignProspectBatchLabel(
      component.campaignRecipientPreview().prospects[0],
    )).toContain('Solar + HVAC');
  });

  it('shows restored campaign recipients first and keeps them editable', () => {
    component.campaignSelectedProspects.set([{id:3,name:'Solar Newark',detail:'solar-newark@example.com'}]);

    const restored = component.campaignFilteredRecipients().find((lead: { id: number }) => lead.id === 3);
    expect(restored).toBeDefined();
    expect(component.campaignProspectSelected(3)).toBeTrue();

    component.toggleCampaignRecipient(restored);
    expect(component.campaignProspectSelected(3)).toBeFalse();
  });

  it('removes hidden unavailable mailboxes from an edited campaign', () => {
    const mailboxes = [
      { id: 'connected-a', status: 'connected' },
      { id: 'disabled-b', status: 'disabled' },
    ];

    expect(component.availableCampaignMailboxIds(
      ['connected-a', 'disabled-b', 'moved-c'],
      mailboxes,
    )).toEqual(['connected-a']);
  });

  it('keeps disconnected mailboxes visible but unavailable in the picker', () => {
    const options = component.campaignMailboxOptions([
      { id: 'connected-a', status: 'connected', connectivityStatus: 'connected', dailySendingLimit: 20, usedToday: 5 },
      { id: 'failed-b', status: 'connected', connectivityStatus: 'disconnected', dailySendingLimit: 20, usedToday: 0 },
      { id: 'disabled-c', status: 'disabled', connectivityStatus: 'disconnected', dailySendingLimit: 20, usedToday: 0 },
    ]);

    expect(options.map((mailbox: { id: string }) => mailbox.id))
      .toEqual(['connected-a', 'failed-b', 'disabled-c']);
    expect(options.map((mailbox: { unavailable: boolean }) => mailbox.unavailable))
      .toEqual([false, true, true]);
    expect(component.campaignMailboxStatusLabel(options[0])).toBe('Connected');
    expect(component.campaignMailboxStatusLabel(options[1])).toBe('Disconnected');

    expect(component.presentCampaignMailboxIds(['connected-a', 'failed-b'], options))
      .toEqual(['connected-a', 'failed-b']);
    component.campaignMailboxes.set(options);
    component.campaignMailboxIds.set(['connected-a', 'failed-b']);
    expect(component.availableSelectedCampaignMailboxes().map((mailbox: { id: string }) => mailbox.id))
      .toEqual(['connected-a']);
    expect(component.campaignMailboxCapacity()).toBe(15);
  });

  it('imports email-less FMCSA prospects and preserves non-generic columns', async () => {
    const importProspects = jasmine.createSpy('importProspects').and.callFake(async (rows: any[]) => ({
      prospects: rows.map((row, index) => ({
        id: index + 1, displayId: `EC-${index + 1}`, name: row.name, type: row.type,
        email: row.email || null, phone: row.phone || null, address: row.address || null,
        website: null, zipcode: null, status: 'Queued', createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(), emailSubject: null, emailBody: null,
        customFields: row.customFields,
      })),
      createdCount: rows.length, existingCount: 0, suppressedCount: 0,
      duplicateRowCount: 0, nonEmailableCount: rows.filter((row) => !row.email).length,
    }));
    component.isSaasSuperAdmin = () => true;
    component.refreshProspects = () => undefined;
    component.campaignsApi = {
      importProspects,
      getAudienceOptions: async () => ({ totalEligibleCount: 1, exclusions: {}, categories: [], batches: [] }),
    };
    const csv = [
      '"Legal Name","DBA Name","USDOT","Email","Office Phone","Mobile Phone"',
      '"Carrier LLC","Carrier DBA","123456","","5551000","5552000"',
    ].join('\n');
    const input = document.createElement('input');
    Object.defineProperty(input, 'files', { value: [new File([csv], 'fmcsa.csv', { type: 'text/csv' })] });

    await component.importCampaignLeads({ target: input } as unknown as Event);

    const rows = importProspects.calls.mostRecent().args[0];
    expect(rows[0].email).toBe('');
    expect(rows[0].name).toBe('Carrier LLC');
    expect(rows[0].phone).toBe('5551000');
    expect(rows[0].customFields).toEqual({
      'Legal Name': 'Carrier LLC', 'DBA Name': 'Carrier DBA', USDOT: '123456',
      'Office Phone': '5551000', 'Mobile Phone': '5552000',
    });
    expect(component.campaignSelectedProspects()).toEqual([]);
  });

  it('adds imported custom fields to the selectable prospect columns', () => {
    component.prospectCustomFieldColumns = signal<string[]>([]);
    component.prospectCustomFieldColumns.set(['USDOT', 'MC Number']);

    expect(component.allProspectColumns().map((column: { label: string }) => column.label))
      .toContain('USDOT');
    expect(component.prospectCustomFieldValue({ customFields: { USDOT: '123456' } }, 'USDOT'))
      .toBe('123456');
  });

  it('edits a completed campaign in place without reselecting old leads', async () => {
    const duplicate = jasmine.createSpy('duplicate').and.resolveTo({ id: 99 });
    const get = jasmine.createSpy('get').and.resolveTo({
      id: 7,
      name: 'Completed outreach',
      status: 'completed',
      mailboxId: 'mailbox-a',
      mailboxIds: ['mailbox-a'],
      sendingTimezone: 'UTC',
      sendingDays: 31,
      sendingStartTime: '09:00',
      sendingEndTime: '17:00',
      dailySendLimit: 50,
      usedToday: 0,
      minSendIntervalSeconds: 60,
      trackOpens: true,
      trackLinks: true,
      audienceType: 'custom',
      audience: { audienceType: 'custom', filters: { prospectIds: [1] } },
      enrolledProspects: [{ id: 1, name: 'Old lead', email: 'old@example.com' }],
      steps: [{ id: 1, position: 1, delayMinutes: 0, subject: 'Hello', htmlBody: '<p>Hello</p>', plainTextBody: 'Hello' }],
    });
    component.campaignsApi = {
      duplicate,
      get,
      getAudienceOptions: async () => ({ totalEligibleCount: 1, exclusions: {}, categories: [] }),
      previewAudience: async () => ({ eligibleCount: 1, exclusions: {}, prospects: [{ id: 1, name: 'Old lead', email: 'old@example.com' }] }),
    };
    const list = jasmine.createSpy('list').and.resolveTo([{
      id: 'mailbox-a', status: 'connected', connectivityStatus: 'connected',
    }]);
    component.mailboxesApi = { list };
    component.managedCampaigns.set([{
      id: 7,
      name: 'Completed outreach',
      status: 'completed',
      emailCount: 1,
      mailboxEmail: 'sender@example.com',
    }]);
    component.selectedManagedCampaignId.set(7);

    await component.editManagedCampaign(null);

    expect(duplicate).not.toHaveBeenCalled();
    expect(get).toHaveBeenCalledOnceWith(7);
    expect(list).toHaveBeenCalledOnceWith(true);
    expect(component.campaignId()).toBe(7);
    expect(component.campaignName()).toBe('Completed outreach');
    expect(component.campaignSelectedProspects()).toEqual([]);
    expect(component.campaignWizardStage()).toBe('audience');
    expect(component.campaignWizardOpen()).toBeTrue();
  });});
