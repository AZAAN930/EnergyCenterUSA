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

    expect(component.campaignFilteredRecipients()[0].id).toBe(3);
    expect(component.campaignProspectSelected(3)).toBeTrue();

    component.toggleCampaignRecipient(component.campaignFilteredRecipients()[0]);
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
});
