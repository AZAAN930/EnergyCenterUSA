import { CommonModule } from '@angular/common';
import { CdkTrapFocus } from '@angular/cdk/a11y';
import { AfterViewChecked, Component, computed, effect, ElementRef, inject, Input, OnDestroy, OnInit, QueryList, signal, ViewChild, ViewChildren, ViewEncapsulation } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { MultiSelectModule } from 'primeng/multiselect';
import { Select, SelectModule } from 'primeng/select';
import {
  CampaignAudienceOptions,
  CampaignAudienceProspect,
  CampaignAudiencePreview,
  CampaignAudienceRequest,
  CampaignAudienceType,
  CampaignDraft,
  CampaignLaunchResult,
  CampaignProspectImportRow,
  CampaignRecipientStatus,
  CampaignResults,
  CampaignStatus,
  CampaignStep,
  CampaignSummary,
  CampaignsService,
} from '../../campaigns.service';
import { ConnectedMailbox, ConnectedMailboxesService } from '../../mailboxes.service';
import { ApiProspect, ProspectsService } from '../../prospects.service';
import { TenantContextService } from '../../tenant-context.service';
import { TabComponentBase } from '../tab-component-base';
import { EcButtonDirective } from '../../shared/ui/button';
import { campaignHtmlToPlainText, campaignPastedHtml, campaignPlainTextToHtml } from './campaign-body-formatting';

type CampaignDelayUnit = 'hours' | 'days' | 'business_days';
type CampaignDelayMode = 'fixed' | 'random' | 'fixed_time' | 'random_time';
type CampaignPreviewMode = 'edit' | 'desktop' | 'mobile' | 'plain';
type CampaignEditorMode = 'plain' | 'html';
type CampaignWizardStage = 'name' | 'audience' | 'preview' | 'confirmed' | 'settings' | 'launch';
type CampaignManagerFilter = 'all' | 'active' | 'draft' | 'completed';
type CampaignEditorStep = CampaignStep & {
  clientId: number;
  delayValue: number;
  delayUnit: CampaignDelayUnit;
  delayMode: CampaignDelayMode;
  delayMaxValue: number;
  sendTimeStart: string;
  sendTimeEnd: string;
};
type CampaignProspectSelection = { id: number; name: string; detail: string };
type CampaignMailboxOption = ConnectedMailbox & { unavailable: boolean };
type CampaignKpiFilter = 'audience' | 'sent' | 'opened' | 'replied' | 'mailboxes' | 'bounced' | 'unsubscribed' | 'completed';
type CampaignAnalyticsSort = 'prospect' | 'email' | 'mailbox' | 'status' | 'timestamp';
type CampaignConfirmation = { title: string; message: string; confirmLabel: string; resolve: (confirmed: boolean) => void };

const trackableLinkPattern = /<a\b[^>]*\bhref\s*=\s*(["'])https?:\/\/[^"']+\1/i;

@Component({
  selector: 'app-campaigns-tab',
  imports: [CommonModule, FormsModule, DatePickerModule, SelectModule, MultiSelectModule, CdkTrapFocus, EcButtonDirective],
  templateUrl: './campaigns.html',
  encapsulation: ViewEncapsulation.None,
})
export class CampaignsTab extends TabComponentBase implements AfterViewChecked, OnDestroy, OnInit {
  protected campaignsOnly = true;
  @ViewChild('bodyEditor') private campaignBodyEditor?: ElementRef<HTMLTextAreaElement | HTMLDivElement>;
  @ViewChildren(Select) private campaignSelects!: QueryList<Select>;
  private readonly campaignsApi = inject(CampaignsService);
  private readonly mailboxesApi = inject(ConnectedMailboxesService);
  private readonly prospectsApi = inject(ProspectsService);
  private readonly tenantContext = inject(TenantContextService);
  private campaignTrigger: HTMLElement | null = null;
  private audienceLoadSequence = 0;
  private audienceSearchSequence = 0;
  private campaignStepSequence = 1;
  private campaignSaveTimer: ReturnType<typeof setTimeout> | null = null;
  private campaignManagerTrigger: HTMLElement | null = null;
  private campaignManagerRefreshTimer?: number;
  private campaignLinkSelection = { start: 0, end: 0 };
  private campaignVisualLinkSelection: Range | null = null;
  private campaignVisualSelection: Range | null = null;
  private readonly campaignLocationReady = signal(false);

  protected readonly campaignManagerOpen = signal(false);
  protected readonly canManageCampaigns = computed(() => {
    const tenant = this.tenantContext.current();
    return !!tenant && (tenant.isSuperAdmin || tenant.permissions.includes('prospects.update'));
  });
  protected readonly isSaasSuperAdmin = computed(() => !!this.tenantContext.current()?.isSuperAdmin);
  protected readonly campaignImporting = signal(false);
  protected readonly campaignImportMessage = signal('');
  protected readonly campaignImportError = signal('');
  protected readonly campaignManagerLoading = signal(false);
  protected readonly campaignManagerError = signal('');
  protected readonly managedCampaigns = signal<CampaignSummary[]>([]);
  protected readonly managedCampaignFilter = signal<CampaignManagerFilter>('all');
  protected readonly selectedManagedCampaignId = signal<number | null>(null);
  protected readonly managedCampaignResults = signal<CampaignResults | null>(null);
  protected readonly managedCampaignDetails = signal<CampaignDraft | null>(null);
  protected readonly managedCampaignKpiFilter = signal<CampaignKpiFilter>('audience');
  protected readonly managedCampaignSort = signal<CampaignAnalyticsSort>('timestamp');
  protected readonly managedCampaignSortDirection = signal<'asc' | 'desc'>('desc');
  protected readonly filteredManagedCampaignRecipients = computed(() => {
    const recipients = this.managedCampaignDetails()?.recipientStatuses ?? [];
    const filtered = this.managedCampaignKpiFilter() === 'sent' ? recipients.filter(recipient => recipient.sentCount > 0)
      : this.managedCampaignKpiFilter() === 'opened' ? recipients.filter(recipient => recipient.openCount > 0)
      : ['replied', 'bounced', 'unsubscribed', 'completed'].includes(this.managedCampaignKpiFilter())
        ? recipients.filter(recipient => recipient.enrollmentStatus === this.managedCampaignKpiFilter()) : recipients;
    const field = this.managedCampaignSort();
    const direction = this.managedCampaignSortDirection() === 'asc' ? 1 : -1;
    return [...filtered].sort((left, right) => {
      const leftValue = field === 'prospect' ? left.prospect.name : field === 'email' ? left.prospect.email
        : field === 'mailbox' ? left.mailboxEmail : field === 'status' ? this.campaignRecipientDeliveryStatus(left)
          : left.statusAt;
      const rightValue = field === 'prospect' ? right.prospect.name : field === 'email' ? right.prospect.email
        : field === 'mailbox' ? right.mailboxEmail : field === 'status' ? this.campaignRecipientDeliveryStatus(right)
          : right.statusAt;
      return String(leftValue ?? '').localeCompare(String(rightValue ?? '')) * direction;
    });
  });
  protected readonly campaignDetailsLoading = signal(false);
  protected readonly managedCampaignAction = signal('');
  protected readonly campaignConfirmation = signal<CampaignConfirmation | null>(null);
  protected readonly campaignMenuId = signal<number | null>(null);
  protected readonly managedCampaignFilters: { label: string; value: CampaignManagerFilter }[] = [
    { label: 'All', value: 'all' },
    { label: 'Active', value: 'active' },
    { label: 'Drafts', value: 'draft' },
    { label: 'Completed', value: 'completed' },
  ];
  protected readonly visibleManagedCampaigns = computed(() => {
    const status = this.managedCampaignFilter();
    return this.managedCampaigns().filter(campaign => {
        if (status === 'all') return true;
        if (status === 'active') return ['scheduled', 'running', 'paused'].includes(campaign.status);
        if (status === 'completed') return campaign.status === 'completed' || campaign.status === 'cancelled';
        return campaign.status === status;
    });
  });
  protected readonly selectedManagedCampaign = computed(() =>
    this.managedCampaigns().find(campaign => campaign.id === this.selectedManagedCampaignId()) ?? null,
  );
  protected readonly campaignPageSummary = computed(() => {
    const campaigns = this.managedCampaigns();
    const active = campaigns.filter(campaign => ['scheduled', 'running', 'paused'].includes(campaign.status));
    const nextSend = active
      .map(campaign => campaign.nextSendAt)
      .filter((value): value is string => !!value)
      .sort()[0] ?? null;
    return {
      activeCount: active.length,
      sentCount: campaigns.reduce((total, campaign) => total + campaign.sentCount, 0),
      replyCount: campaigns.reduce((total, campaign) => total + campaign.replyCount, 0),
      nextSend: nextSend
        ? this.formatCampaignTimestamp(nextSend)
        : '—',
    };
  });

  protected readonly campaignWizardOpen = signal(false);
  protected readonly editingExistingCampaign = signal(false);
  private readonly editingCompletedCampaignSourceId = signal<number | null>(null);
  protected readonly editingPausedCampaign = signal(false);
  protected readonly campaignWizardStage = signal<CampaignWizardStage>('name');
  protected readonly campaignDiscardOpen = signal(false);
  protected readonly campaignAudienceLoading = signal(false);
  protected readonly campaignAudienceError = signal('');
  protected readonly campaignAudienceOptions = signal<CampaignAudienceOptions | null>(null);
  protected readonly campaignRecipientPreview = signal<CampaignAudiencePreview | null>(null);
  protected readonly campaignRecipientSearch = signal('');
  protected readonly campaignRecipientCategories = signal<string[]>([]);
  protected readonly campaignRecipientLocations = signal<string[]>([]);
  protected readonly campaignRecipientBatchIds = signal<string[]>([]);
  protected readonly campaignRecipientStatus = signal('');
  protected readonly campaignRecipientSort = signal<'name' | 'email' | 'location'>('name');
  protected readonly campaignRecipientColumnMenuOpen = signal(false);
  private readonly campaignRecipientHiddenColumns = signal<Set<string>>(this.loadCampaignRecipientHiddenColumns());
  protected readonly campaignRecipientColumns = computed(() => [
    { id: 'company', label: 'Company' },
    { id: 'category', label: 'Category' },
    { id: 'email', label: 'Email' },
    { id: 'status', label: 'Status' },
    { id: 'location', label: 'Location' },
    ...this.campaignRecipientCustomColumns().map((label) => ({ id: 'custom:' + label, label })),
  ]);
  protected readonly campaignPersonalizationTokens = computed(() => [
    { label: 'Name', token: '{{name}}' },
    { label: 'Company', token: '{{company}}' },
    { label: 'Email', token: '{{email}}' },
    { label: 'Category', token: '{{type}}' },
    { label: 'Status', token: '{{status}}' },
    { label: 'Location', token: '{{location}}' },
    ...this.campaignRecipientCustomColumns().map(label => ({ label, token: `{{${label}}}` })),
  ]);
  protected readonly campaignRecipientPage = signal(1);
  protected readonly campaignRecipientPageSize = signal(10);
  protected readonly campaignRecipientPageSizeOptions = [10, 20, 50, 100];
  protected readonly campaignRecipientStatusOptions = [
    { label: 'All statuses', value: '' },
    { label: 'Queued', value: 'Queued' },
    { label: 'Email sent', value: 'Email Sent' },
    { label: 'Email opened', value: 'Email Opened' },
  ];
  protected readonly campaignRecipientSortOptions = [
    { label: 'Sort: Company', value: 'name' },
    { label: 'Sort: Email', value: 'email' },
    { label: 'Sort: Location', value: 'location' },
  ];
  protected readonly campaignAudiencePreview = signal<CampaignAudiencePreview | null>(null);
  protected readonly selectedCampaignAudience = signal<CampaignAudienceType | null>(null);
  protected readonly expandedAudienceSection = signal<'category' | 'custom' | null>(null);
  protected readonly selectedCampaignCategories = signal<string[]>([]);
  protected readonly campaignSearchQuery = signal('');
  protected readonly campaignSelectedProspects = signal<CampaignProspectSelection[]>([]);
  protected readonly campaignSearchResults = signal<ApiProspect[]>([]);
  protected readonly campaignSearchLoading = signal(false);
  protected readonly campaignSearchOpen = signal(false);
  protected readonly campaignCustomCreatedFrom = signal('');
  protected readonly campaignCustomCreatedTo = signal('');
  protected readonly campaignCustomCreatedFromDate = computed(() =>
    this.parseCampaignDateKey(this.campaignCustomCreatedFrom()),
  );
  protected readonly campaignCustomCreatedToDate = computed(() =>
    this.parseCampaignDateKey(this.campaignCustomCreatedTo()),
  );
  protected readonly campaignPreviewLoading = signal(false);
  protected readonly campaignPreviewError = signal('');
  protected readonly campaignId = signal<number | null>(null);
  protected readonly campaignName = signal('');
  protected readonly campaignNameRequired = signal(false);
  protected readonly campaignMailboxes = signal<CampaignMailboxOption[]>([]);
  protected readonly campaignMailboxIds = signal<string[]>([]);
  protected readonly campaignSendingTimezone = signal(localStorage.getItem('pulse.display-timezone') || 'America/New_York');
  protected readonly campaignStartMode = signal<'now' | 'scheduled'>('now');
  protected readonly campaignScheduledDate = signal('');
  protected readonly campaignScheduledDateValue = computed(() =>
    this.parseCampaignDateKey(this.campaignScheduledDate()),
  );
  protected readonly campaignScheduledTime = signal('09:00');
  protected readonly campaignScheduledTimeValue = computed(() => this.campaignTimeValue(this.campaignScheduledTime()));
  protected readonly campaignMinimumStartDate = this.campaignDateKey(new Date());
  protected readonly campaignMinimumStartDateValue = this.parseCampaignDateKey(this.campaignMinimumStartDate);
  protected readonly campaignScheduledStartError = computed(() => {
    if (this.campaignStartMode() !== 'scheduled') return '';
    const date = this.campaignScheduledDate();
    const time = this.campaignScheduledTime();
    if (!date || !time) return 'Choose a start date and time.';
    if (date < this.campaignMinimumStartDate) return 'Choose a future date.';
    const day = new Date(`${date}T12:00:00`).getDay();
    const dayBit = 1 << (day === 0 ? 6 : day - 1);
    if (!this.campaignSendingDaySelected(dayBit)) return 'Choose one of your active sending days.';
    if (time < this.campaignSendingStartTime() || time >= this.campaignSendingEndTime())
      return `Choose a time from ${this.campaignSendingStartTime()} to ${this.campaignSendingEndTime()}.`;
    return '';
  });
  protected unsubscribeFeedback(recipient:CampaignRecipientStatus):string {
    const labels:Record<string,string>={too_many:'Too many emails',not_relevant:'Content was not relevant',never_signed_up:'Never signed up',not_interested:'No longer interested',other:'Other'};
    const code=recipient.unsubscribeFeedbackCode;
    const label=code?labels[code]??code:'No feedback';
    return recipient.unsubscribeFeedbackText?`${label} — ${recipient.unsubscribeFeedbackText}`:label;
  }
  protected readonly campaignTimezoneOptions = this.buildCampaignTimezoneOptions();
  protected readonly campaignSendingDays = signal(31);
  protected readonly campaignSendingStartTime = signal('09:00');
  protected readonly campaignSendingEndTime = signal('17:00');
  protected readonly campaignSendingStartTimeValue = computed(() => this.campaignTimeValue(this.campaignSendingStartTime()));
  protected readonly campaignSendingEndTimeValue = computed(() => this.campaignTimeValue(this.campaignSendingEndTime()));
  protected readonly campaignDailySendLimit = signal(50);
  protected readonly campaignUsedToday = signal(0);
  protected readonly campaignMinSendIntervalSeconds = signal(60);
  protected readonly campaignTrackOpens = signal(false);
  protected readonly campaignTrackLinks = signal(false);
  protected readonly campaignLinkOpen = signal(false);
  protected readonly campaignLinkText = signal('');
  protected readonly campaignLinkUrl = signal('https://');
  protected readonly campaignLinkError = signal('');
  protected readonly campaignHasTrackableLinks = computed(() =>
    this.campaignSteps().some((step) => trackableLinkPattern.test(step.htmlBody)),
  );
  protected readonly campaignSendingDayOptions = [
    { label: 'Mon', bit: 1 }, { label: 'Tue', bit: 2 }, { label: 'Wed', bit: 4 },
    { label: 'Thu', bit: 8 }, { label: 'Fri', bit: 16 }, { label: 'Sat', bit: 32 }, { label: 'Sun', bit: 64 },
  ];
  protected readonly campaignSteps = signal<CampaignEditorStep[]>([]);
  protected readonly selectedCampaignStepIndex = signal(0);
  protected readonly campaignPreviewMode = signal<CampaignPreviewMode>('edit');
  protected readonly campaignEditorMode = signal<CampaignEditorMode>('plain');
  protected readonly campaignVariableMenuOpen = signal(false);
  protected readonly campaignSaveState = signal<'idle' | 'saving' | 'saved' | 'error'>('idle');
  protected readonly campaignTestEmail = signal('');
  protected readonly campaignTestSending = signal(false);
  protected readonly campaignTestMessage = signal('');
  protected readonly campaignLaunchLoading = signal(false);

  private readonly campaignLocationSync = effect(() => {
    if (!this.campaignLocationReady()) return;
    const url = new URL(window.location.href);
    const draftId = this.campaignWizardOpen() ? this.campaignId() : null;
    if (draftId !== null) {
      url.searchParams.set('campaign', String(draftId));
      url.searchParams.set('stage', this.campaignWizardStage());
    } else {
      url.searchParams.delete('campaign');
      url.searchParams.delete('stage');
    }
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
  });
  protected readonly campaignLaunchError = signal('');
  protected readonly campaignLaunchResult = signal<CampaignLaunchResult | null>(null);
  protected readonly selectedCampaignStep = computed(
    () => this.campaignSteps()[this.selectedCampaignStepIndex()] ?? null,
  );
  protected readonly selectedCampaignMailboxes = computed(() => {
    const selected = new Set(this.campaignMailboxIds());
    return this.campaignMailboxes().filter((mailbox) => selected.has(mailbox.id));
  });
  protected readonly availableSelectedCampaignMailboxes = computed(() =>
    this.selectedCampaignMailboxes().filter((mailbox) => !mailbox.unavailable),
  );
  protected readonly campaignMailboxAddress = computed(() => {
    const mailboxes = this.selectedCampaignMailboxes();
    if (!mailboxes.length) return 'No mailboxes selected';
    return mailboxes.length === 1 ? mailboxes[0].emailAddress : `${mailboxes.length} mailboxes selected`;
  });
  protected readonly campaignMailboxCapacity = computed(() =>
    this.availableSelectedCampaignMailboxes().reduce(
      (total, mailbox) => total + Math.max(0, mailbox.dailySendingLimit - mailbox.usedToday), 0,
    ),
  );
  protected readonly campaignMailboxDailyLimit = computed(() =>
    this.availableSelectedCampaignMailboxes().reduce(
      (total, mailbox) => total + Math.max(0, mailbox.dailySendingLimit), 0,
    ),
  );
  protected readonly campaignCompanyDailyLimit = computed(() =>
    this.campaignMailboxes()[0]?.companyDailySendingLimit ?? 0,
  );
  protected readonly campaignCompanyUsedToday = computed(() =>
    this.campaignMailboxes()[0]?.companyUsedToday ?? 0,
  );
  protected readonly campaignCanOverrideCompanyDailyLimit = computed(() =>
    this.tenantContext.current()?.isSuperAdmin === true,
  );
  protected readonly campaignDailySendLimitMaximum = computed(() => {
    const mailboxLimit = this.campaignMailboxDailyLimit();
    if (!mailboxLimit) return 0;
    return this.campaignCanOverrideCompanyDailyLimit()
      ? mailboxLimit
      : Math.min(mailboxLimit, this.campaignCompanyDailyLimit());
  });
  protected readonly campaignDailySendLimitInvalid = computed(() =>
    this.campaignDailySendLimit() < 1 || this.campaignDailySendLimit() > this.campaignDailySendLimitMaximum(),
  );
  protected readonly campaignCompanyRemainingCapacity = computed(() =>
    Math.max(0, this.campaignCompanyDailyLimit() - this.campaignCompanyUsedToday()),
  );
  protected readonly campaignRemainingCapacity = computed(() =>
    Math.max(0, this.campaignDailySendLimit() - this.campaignUsedToday()),
  );
  protected readonly campaignEffectiveCapacity = computed(() => Math.min(
    this.campaignRemainingCapacity(),
    this.campaignCompanyRemainingCapacity(),
    this.campaignMailboxCapacity(),
  ));
  protected readonly campaignAudienceSummary = computed(() => {
    if (this.selectedCampaignAudience() === 'all_eligible') return 'Everyone eligible';
    if (this.selectedCampaignAudience() === 'custom') return 'Custom audience';
    const categories = this.selectedCampaignCategories();
    return categories.length <= 2 ? categories.join(', ') : `${categories.length} categories`;
  });
  protected readonly campaignExcludedCount = computed(() => {
    const exclusions = this.campaignAudiencePreview()?.exclusions;
    return exclusions
      ? exclusions.invalidEmailCount +
      exclusions.unsubscribedCount +
      exclusions.alreadyEnrolledCount
      : 0;
  });
  protected readonly campaignDelayUnits = [
    { label: 'Hours', value: 'hours' },
    { label: 'Days', value: 'days' },
  ];
  protected readonly campaignDelayModes: ReadonlyArray<{ label: string; value: CampaignDelayMode }> = [
    { label: 'Fixed delay', value: 'fixed' },
    { label: 'Random delay', value: 'random' },
    { label: 'Fixed send time', value: 'fixed_time' },
    { label: 'Random time window', value: 'random_time' },
  ];
  protected readonly campaignAudienceDirty = computed(
    () => this.selectedCampaignAudience() !== null || this.campaignWizardStage() !== 'audience',
  );
  protected readonly canReviewCampaignAudience = computed(() => {
    return this.campaignSelectedProspects().length > 0;
  });
  protected readonly campaignRecipientLocationOptions = computed(() =>
    [...new Set((this.campaignRecipientPreview()?.prospects ?? [])
      .map((prospect) => this.campaignProspectLocation(prospect))
      .filter((location) => location !== '—'))].sort((left, right) => left.localeCompare(right)),
  );
  protected readonly campaignRecipientCustomColumns = computed(() =>
    [...new Set((this.campaignRecipientPreview()?.prospects ?? [])
      .flatMap((prospect) => Object.keys(prospect.customFields ?? {})))],
  );
  protected campaignRecipientCustomValue(prospect: CampaignAudienceProspect, column: string): string {
    return prospect.customFields?.[column] ?? '—';
  }
  protected toggleCampaignRecipientColumnMenu(): void {
    this.campaignRecipientColumnMenuOpen.update((open) => !open);
  }
  protected campaignRecipientColumnVisible(column: string): boolean {
    return !this.campaignRecipientHiddenColumns().has(column);
  }

  protected toggleCampaignRecipientColumn(column: string): void {
    const visibleCount = this.campaignRecipientColumns()
      .filter((item) => this.campaignRecipientColumnVisible(item.id)).length;
    if (this.campaignRecipientColumnVisible(column) && visibleCount <= 1) return;
    this.campaignRecipientHiddenColumns.update((current) => {
      const next = new Set(current);
      if (next.has(column)) next.delete(column); else next.add(column);
      localStorage.setItem('pulse.campaigns.hidden-recipient-columns', JSON.stringify([...next]));
      return next;
    });
  }

  private loadCampaignRecipientHiddenColumns(): Set<string> {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem('pulse.campaigns.hidden-recipient-columns') ?? '[]');
      return new Set(Array.isArray(saved) ? saved.filter((item): item is string => typeof item === 'string') : []);
    } catch {
      return new Set();
    }
  }
  protected readonly campaignRecipientCategoryOptions = computed(() =>
    (this.campaignAudienceOptions()?.categories ?? []).map((category) => ({
      label: this.formatCategoryLabel(category.name),
      value: category.name,
    })),
  );
  protected readonly campaignRecipientBatchOptions = computed(() =>
    (this.campaignAudienceOptions()?.batches ?? []).map((batch) => ({
      label: batch.name.replaceAll('Â·', '·'),
      value: batch.id,
      eligibleCount: batch.eligibleCount,
      totalCount: batch.totalCount,
      categories: batch.categories,
      zipCodes: batch.zipCodes,
    })),
  );

  protected closeOtherCampaignSelects(activeSelect: Select): void {
    for (const select of this.campaignSelects) {
      if (select !== activeSelect && select.overlayVisible) select.hide();
    }
  }

  private closeCampaignSelectOverlays(): void {
    this.campaignSelects?.forEach((select) => {
      if (select.overlayVisible) select.hide();
    });
  }
  protected readonly campaignFilteredRecipients = computed(() => {
    const query = this.campaignRecipientSearch().trim().toLowerCase();
    const categories = this.campaignRecipientCategories();
    const locations = this.campaignRecipientLocations();
    const batchIds = this.campaignRecipientBatchIds();
    const status = this.campaignRecipientStatus();
    const selectedIds = new Set(this.campaignSelectedProspects().map((prospect) => prospect.id));
    const hasActiveFilter = !!query || categories.length > 0 || locations.length > 0
      || batchIds.length > 0 || !!status;
    const recipients = this.campaignRecipientPreview()?.prospects ?? [];
    if (!selectedIds.size && !hasActiveFilter) return [];
    return [...recipients]
      .filter((prospect) => !selectedIds.size || selectedIds.has(prospect.id))
      .filter((prospect) => !categories.length || categories.includes(prospect.type))
      .filter((prospect) => !locations.length || locations.includes(this.campaignProspectLocation(prospect)))
      .filter((prospect) => !batchIds.length || (!!prospect.sourceJobId && batchIds.includes(prospect.sourceJobId)))
      .filter((prospect) => !status || (prospect.status || 'Queued') === status)
      .filter((prospect) => !query || [prospect.name, prospect.email, prospect.type,
      prospect.address, prospect.zipcode, prospect.displayId]
        .some((value) => value?.toLowerCase().includes(query)))
      .sort((left, right) => {
        const field = this.campaignRecipientSort();
        const leftValue = field === 'location' ? this.campaignProspectLocation(left) : left[field];
        const rightValue = field === 'location' ? this.campaignProspectLocation(right) : right[field];
        return leftValue.localeCompare(rightValue);
      });
  });
  protected readonly campaignRecipientPageCount = computed(() =>
    Math.max(1, Math.ceil(this.campaignFilteredRecipients().length / this.campaignRecipientPageSize())),
  );
  protected readonly campaignVisibleRecipients = computed(() => {
    const start = (Math.min(this.campaignRecipientPage(), this.campaignRecipientPageCount()) - 1)
      * this.campaignRecipientPageSize();
    return this.campaignFilteredRecipients().slice(start, start + this.campaignRecipientPageSize());
  });
  protected readonly campaignRecipientAllSelected = computed(() => {
    const recipients = this.campaignFilteredRecipients();
    return recipients.length > 0
      && recipients.every((prospect) => this.campaignProspectSelected(prospect.id));
  });
  protected readonly campaignRecipientSelectionPartial = computed(() => {
    const recipients = this.campaignFilteredRecipients();
    const selectedCount = recipients.filter((prospect) => this.campaignProspectSelected(prospect.id)).length;
    return selectedCount > 0 && selectedCount < recipients.length;
  });

  ngAfterViewChecked(): void {
    const editor = this.campaignBodyEditor?.nativeElement;
    const step = this.selectedCampaignStep();
    if (!(editor instanceof HTMLDivElement) || !step) return;
    const stepKey = String(step.clientId);
    if (editor.dataset['campaignStep'] === stepKey) return;
    editor.innerHTML = step.htmlBody ?? '';
    editor.dataset['campaignStep'] = stepKey;
  }

  ngOnInit(): void {
    if (!this.campaignsOnly) return;
    queueMicrotask(async () => {
      const params = new URLSearchParams(window.location.search);
      const draftId = Number(params.get('campaign'));
      const stage = params.get('stage') as CampaignWizardStage;
      await this.openCampaignManager(null);
      if (Number.isInteger(draftId) && draftId > 0 && this.managedCampaigns().some(item => item.id === draftId)) {
        await this.selectManagedCampaign(draftId);
        await this.editManagedCampaign(null);
        if (['audience', 'preview', 'confirmed', 'settings', 'launch'].includes(stage))
          this.campaignWizardStage.set(stage);
      }
      this.campaignLocationReady.set(true);
    });
  }

  public async openCampaignManager(trigger: EventTarget | null): Promise<void> {
    this.campaignManagerTrigger = trigger instanceof HTMLElement ? trigger : null;
    this.campaignManagerOpen.set(true); this.campaignManagerError.set('');
    this.startCampaignManagerRefresh();
    await this.loadManagedCampaigns();
  }

  protected closeCampaignManager(): void {
    if (this.campaignsOnly) return;
    this.stopCampaignManagerRefresh();
    this.campaignManagerOpen.set(false); this.managedCampaignResults.set(null); this.managedCampaignDetails.set(null); this.selectedManagedCampaignId.set(null);
    queueMicrotask(() => this.campaignManagerTrigger?.focus());
  }

  protected async loadManagedCampaigns(selectId?: number): Promise<void> {
    this.campaignManagerLoading.set(true); this.campaignManagerError.set('');
    try {
      const campaigns = await this.campaignsApi.list(); this.managedCampaigns.set(campaigns);
      this.campaignManagerLoading.set(false);
      const visible = this.visibleManagedCampaigns();
      const id: number | null = (visible.some(item => item.id === selectId) ? selectId : (visible.some(item => item.id === this.selectedManagedCampaignId()) ? this.selectedManagedCampaignId() : visible[0]?.id)) ?? null;
      if (id !== null) await this.selectManagedCampaign(id); else { this.selectedManagedCampaignId.set(null); this.managedCampaignResults.set(null); }
    } catch (error) { this.campaignManagerError.set(error instanceof Error ? error.message : 'Campaigns could not be loaded.'); }
    finally { this.campaignManagerLoading.set(false); }
  }

  protected async filterManagedCampaigns(status: CampaignManagerFilter): Promise<void> {
    this.managedCampaignFilter.set(status); this.managedCampaignResults.set(null); this.managedCampaignDetails.set(null);
    const first = this.visibleManagedCampaigns()[0];
    if (first) await this.selectManagedCampaign(first.id); else this.selectedManagedCampaignId.set(null);
  }

  protected async selectManagedCampaign(id: number): Promise<void> {
    this.managedCampaignKpiFilter.set('audience');
    this.selectedManagedCampaignId.set(id); this.managedCampaignResults.set(null); this.managedCampaignDetails.set(null); this.campaignManagerError.set('');
    this.campaignDetailsLoading.set(true);
    const campaign = this.managedCampaigns().find(item => item.id === id);
    if (campaign) this.managedCampaignResults.set({ ...campaign, campaignId: campaign.id });
    try {
      this.managedCampaignDetails.set(await this.campaignsApi.get(id));
    }
    catch (error) { this.campaignManagerError.set(error instanceof Error ? error.message : 'Campaign details could not be loaded.'); }
    finally { this.campaignDetailsLoading.set(false); }
  }

  private startCampaignManagerRefresh(): void {
    if (this.campaignManagerRefreshTimer) return;
    this.campaignManagerRefreshTimer = window.setInterval(() => {
      const id = this.selectedManagedCampaignId();
      if (this.campaignManagerOpen() && id !== null) void this.refreshManagedCampaign(id);
    }, 30_000);
  }

  private stopCampaignManagerRefresh(): void {
    if (this.campaignManagerRefreshTimer) window.clearInterval(this.campaignManagerRefreshTimer);
    this.campaignManagerRefreshTimer = undefined;
  }

  ngOnDestroy(): void {
    this.closeCampaignSelectOverlays();
    this.stopCampaignManagerRefresh();
  }

  private async refreshManagedCampaign(id: number): Promise<void> {
    try {
      const [campaigns, details] = await Promise.all([
        this.campaignsApi.list(),
        this.campaignsApi.get(id),
      ]);
      this.managedCampaigns.set(campaigns);
      const campaign = campaigns.find(item => item.id === id);
      if (campaign && this.selectedManagedCampaignId() === id) {
        this.managedCampaignResults.set({ ...campaign, campaignId: id });
        this.managedCampaignDetails.set(details);
      }
    } catch {
      // Keep the last known metrics visible until the next refresh succeeds.
    }
  }

  private requestCampaignConfirmation(title: string, message: string, confirmLabel: string): Promise<boolean> {
    return new Promise(resolve => this.campaignConfirmation.set({ title, message, confirmLabel, resolve }));
  }

  protected resolveCampaignConfirmation(confirmed: boolean): void {
    const request = this.campaignConfirmation();
    if (!request) return;
    this.campaignConfirmation.set(null);
    request.resolve(confirmed);
  }
  protected async runManagedCampaignAction(action: 'pause' | 'runNow' | 'resume' | 'stop' | 'duplicate'): Promise<void> {
    const campaign = this.selectedManagedCampaign(); if (!campaign || this.managedCampaignAction()) return;
    if (action === 'runNow' && !await this.requestCampaignConfirmation('Run campaign now?', `Untouched first emails in "${campaign.name}" will become eligible immediately. Daily limits and mailbox pacing still apply.`, 'Run now')) return;
    if (action === 'stop' && !await this.requestCampaignConfirmation('Stop campaign?', `No further emails will be sent from “${campaign.name}”.`, 'Stop campaign')) return;
    this.managedCampaignAction.set(action); this.campaignManagerError.set('');
    try {
      if (action === 'duplicate') {
        const copy = await this.campaignsApi.duplicate(campaign.id); this.managedCampaignFilter.set('draft'); await this.loadManagedCampaigns(copy.id);
      } else {
        await this.campaignsApi[action](campaign.id);
        this.managedCampaignFilter.set(action === 'stop' ? 'completed' : 'active');
        await this.loadManagedCampaigns(campaign.id);
      }
    } catch (error) { this.campaignManagerError.set(error instanceof Error ? error.message : 'The campaign could not be updated.'); }
    finally { this.managedCampaignAction.set(''); }
  }

  protected toggleCampaignMenu(id: number, event: Event): void {
    event.stopPropagation();
    this.campaignMenuId.update(openId => openId === id ? null : id);
  }

  protected async removeManagedCampaign(campaign: CampaignSummary, event: Event): Promise<void> {
    event.stopPropagation();
    this.campaignMenuId.set(null);
    if (!await this.requestCampaignConfirmation('Remove campaign permanently?', `“${campaign.name}” and its sending history will be permanently deleted. This cannot be undone.`, 'Remove campaign')) return;
    this.managedCampaignAction.set('remove-' + campaign.id);
    this.campaignManagerError.set('');
    try {
      await this.campaignsApi.delete(campaign.id);
      await this.loadManagedCampaigns();
    } catch (error) {
      this.campaignManagerError.set(error instanceof Error ? error.message : 'The campaign could not be removed.');
    } finally {
      this.managedCampaignAction.set('');
    }
  }
  protected managedCampaignStatusLabel(status: CampaignStatus): string {
    return status === 'cancelled' ? 'Stopped' : status[0].toUpperCase() + status.slice(1);
  }

  protected managedCampaignCount(status: CampaignManagerFilter): number {
    if (status === 'all') return this.managedCampaigns().length;
    if (status === 'active') return this.managedCampaigns().filter(campaign => ['scheduled', 'running', 'paused'].includes(campaign.status)).length;
    return this.managedCampaigns().filter(campaign => status === 'completed' ? campaign.status === 'completed' || campaign.status === 'cancelled' : campaign.status === status).length;
  }

  protected setManagedCampaignKpiFilter(filter: CampaignKpiFilter): void {
    this.managedCampaignKpiFilter.set(filter);
  }

  protected managedCampaignKpiFilterLabel(): string {
    const labels: Record<CampaignKpiFilter, string> = {
      audience: 'All audience', sent: 'Sent', opened: 'Opened', replied: 'Replied',
      mailboxes: 'By mailbox', bounced: 'Bounced', unsubscribed: 'Unsubscribed', completed: 'Completed',
    };
    return labels[this.managedCampaignKpiFilter()];
  }

  protected managedCampaignRate(value: number, total: number): string {
    return total ? `${((value / total) * 100).toFixed(1)}%` : '0%';
  }

  protected campaignStartSummary(): string {
    if (this.campaignStartMode() === 'now') return 'Immediately after review';
    const date = this.campaignScheduledDate();
    const time = this.campaignScheduledTime();
    return date && time ? date + ' at ' + time + ' (' + this.campaignSendingTimezone() + ')' : 'Scheduled start not set';
  }

  protected setCampaignStartMode(mode: 'now' | 'scheduled'): void {
    this.campaignStartMode.set(mode);
    if (mode === 'scheduled' && !this.campaignScheduledDate()) {
      const nextStart = new Date();
      do nextStart.setDate(nextStart.getDate() + 1);
      while (!this.campaignSendingDaySelected(1 << (nextStart.getDay() === 0 ? 6 : nextStart.getDay() - 1)));
      this.campaignScheduledDate.set(this.campaignDateKey(nextStart));
      this.campaignScheduledTime.set(this.campaignSendingStartTime());
    }
  }

  protected updateCampaignScheduledDate(value: Date | null): void {
    this.campaignScheduledDate.set(value ? this.campaignDateKey(value) : '');
  }

  protected updateCampaignScheduledTime(value: Date | null): void {
    this.campaignScheduledTime.set(this.campaignTimeKey(value));
  }

  protected updateCampaignSendingTime(kind: 'start' | 'end', value: Date | null): void {
    const time = this.campaignTimeKey(value);
    (kind === 'start' ? this.campaignSendingStartTime : this.campaignSendingEndTime).set(time);
    this.campaignFieldChanged();
  }

  protected campaignScheduleSummary(): string {
    const days = this.campaignSendingDayOptions.filter(day => this.campaignSendingDaySelected(day.bit)).map(day => day.label).join(', ');
    return `${days || 'No days'} · ${this.campaignSendingStartTime()}–${this.campaignSendingEndTime()} ${this.campaignSendingTimezone()} · ${this.campaignDailySendLimit()}/day`;
  }

  protected async createCampaignFromHub(_trigger: EventTarget | null): Promise<void> {
    this.stopCampaignManagerRefresh();
    this.campaignManagerOpen.set(false);
    await this.openCampaignWizard(this.campaignManagerTrigger);
  }

  protected async editManagedCampaign(trigger: EventTarget | null): Promise<void> {
    const campaign = this.selectedManagedCampaign();
    if (!campaign || !['draft', 'paused', 'completed', 'cancelled'].includes(campaign.status)) return;
    this.campaignTrigger = trigger instanceof HTMLElement ? trigger : this.campaignManagerTrigger;
    this.campaignManagerError.set(''); this.managedCampaignAction.set('edit');
    try {
      const editingCompletedCampaign = ['completed', 'cancelled'].includes(campaign.status);
      const [details, mailboxes, options, recipients] = await Promise.all([
        this.campaignsApi.get(campaign.id),
        this.mailboxesApi.list(true),
        this.campaignsApi.getAudienceOptions(),
        this.campaignsApi.previewAudience({ audienceType: 'all_eligible' }),
      ]);
      this.resetCampaignWizard();
      this.editingExistingCampaign.set(true);
      this.editingCompletedCampaignSourceId.set(null);
      this.editingPausedCampaign.set(details.status === 'paused');
      this.campaignId.set(details.id);
      this.campaignName.set(details.name === 'Untitled campaign' ? '' : details.name);
      this.campaignMailboxIds.set(this.presentCampaignMailboxIds(
        details.mailboxIds?.length ? details.mailboxIds : [details.mailboxId],
        mailboxes,
      )); this.campaignSendingTimezone.set(details.sendingTimezone);
      localStorage.setItem('pulse.display-timezone', details.sendingTimezone);
      this.campaignSendingDays.set(details.sendingDays ?? 31);
      this.campaignSendingStartTime.set(details.sendingStartTime ?? '09:00');
      this.campaignSendingEndTime.set(details.sendingEndTime ?? '17:00');
      this.campaignDailySendLimit.set(details.dailySendLimit ?? 50);
      this.campaignUsedToday.set(details.usedToday ?? 0);
      this.campaignMinSendIntervalSeconds.set(details.minSendIntervalSeconds ?? 60);
      this.campaignTrackOpens.set(details.trackOpens ?? false);
      this.campaignTrackLinks.set(details.trackLinks ?? false);
      this.campaignMailboxes.set(this.campaignMailboxOptions(mailboxes));
      const dailyLimitMaximum = this.campaignDailySendLimitMaximum();
      if (dailyLimitMaximum && this.campaignDailySendLimit() > dailyLimitMaximum)
        this.campaignDailySendLimit.set(dailyLimitMaximum);
      this.campaignAudienceOptions.set(options);
      const enrolled = details.enrolledProspects ?? [];
      const recipientMap = new Map(recipients.prospects.map((prospect) => [prospect.id, prospect]));
      for (const prospect of enrolled) recipientMap.set(prospect.id, prospect);
      this.campaignRecipientPreview.set({ ...recipients, prospects: [...recipientMap.values()] });
      const audience = details.audience ?? { audienceType: details.audienceType };
      this.selectedCampaignAudience.set(audience.audienceType);
      this.selectedCampaignCategories.set(audience.categories ?? (audience.category ? [audience.category] : []));
      const selectedIds = editingCompletedCampaign ? [] : (details.status === 'draft' ? (audience.filters?.prospectIds ?? []) : enrolled.map((prospect) => prospect.id));
      this.campaignSelectedProspects.set(selectedIds.map((id) => {
        const prospect = recipientMap.get(id);
        return { id, name: prospect?.name ?? `Prospect ${id}`, detail: prospect ? [prospect.email, this.campaignProspectLocation(prospect)].filter(Boolean).join(' · ') : 'Saved selection' };
      }));
      this.campaignCustomCreatedFrom.set(audience.filters?.createdFrom ?? '');
      this.campaignCustomCreatedTo.set(audience.filters?.createdTo ?? '');
      this.campaignSteps.set((details.steps ?? []).map((step) => this.campaignEditorStep(step)));
      this.syncCampaignLinkTracking();
      this.campaignSaveState.set('saved'); this.campaignWizardStage.set('audience');
      this.stopCampaignManagerRefresh();
      this.campaignManagerOpen.set(false); this.campaignWizardOpen.set(true);
    } catch (error) { this.campaignManagerError.set(error instanceof Error ? error.message : 'The draft could not be opened.'); }
    finally { this.managedCampaignAction.set(''); }
  }

  protected handleCampaignEscape(): void {
    if (this.campaignDiscardOpen()) { this.campaignDiscardOpen.set(false); return; }
    if (this.campaignManagerOpen()) { this.closeCampaignManager(); return; }
    if (this.campaignWizardOpen()) this.requestCloseCampaignWizard();
  }

  protected async openCampaignWizard(trigger: EventTarget | null): Promise<void> {
    this.campaignTrigger = trigger instanceof HTMLElement ? trigger : null;
    this.resetCampaignWizard();
    this.campaignName.set('');
    this.campaignWizardStage.set('audience');
    this.campaignWizardOpen.set(true);
    await this.loadCampaignAudienceOptions();
  }

  protected async continueFromCampaignName(): Promise<void> {
    const name = this.campaignName().trim();
    if (!name) return;
    this.campaignName.set(name);
    this.campaignWizardStage.set('audience');
    await this.loadCampaignAudienceOptions();
  }

  protected async loadCampaignAudienceOptions(): Promise<void> {
    const sequence = ++this.audienceLoadSequence;
    this.campaignAudienceLoading.set(true);
    this.campaignAudienceError.set('');
    try {
      const [options, recipients] = await Promise.all([
        this.campaignsApi.getAudienceOptions(),
        this.campaignsApi.previewAudience({ audienceType: 'all_eligible' }),
      ]);
      if (sequence === this.audienceLoadSequence) {
        this.campaignAudienceOptions.set(options);
        this.campaignRecipientPreview.set(recipients);
        this.selectedCampaignAudience.set('custom');
      }
    } catch (error) {
      if (sequence === this.audienceLoadSequence) {
        this.campaignAudienceError.set(
          error instanceof Error
            ? error.message
            : 'Audience options could not be loaded. Check your connection and try again.',
        );
      }
    } finally {
      if (sequence === this.audienceLoadSequence) this.campaignAudienceLoading.set(false);
    }
  }

  protected async importCampaignLeads(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file || this.campaignImporting() || !this.isSaasSuperAdmin()) return;
    if (!/\.(xlsx|csv)$/i.test(file.name)) {
      this.campaignImportError.set('Choose an Excel .xlsx workbook or CSV file.');
      return;
    }
    this.campaignImporting.set(true);
    this.campaignImportError.set('');
    this.campaignImportMessage.set('');
    try {
      const normalize = (value: string) => value.trim().toLowerCase().replace(/[^a-z0-9]+/g, '');
      type CampaignImportField = Exclude<keyof CampaignProspectImportRow, 'customFields'>;
      const aliases: Record<string, CampaignImportField> = {
        name: 'name', company: 'name', companyname: 'name', prospect: 'name', businessname: 'name',
        legalname: 'name', dbaname: 'name',
        type: 'type', category: 'type', industry: 'type', businesstype: 'type', cargo: 'type',
        email: 'email', emailaddress: 'email', phone: 'phone', phonenumber: 'phone',
        officephone: 'phone', mobilephone: 'phone',
        address: 'address', location: 'address', city: 'address', state: 'address',
        website: 'website', url: 'website',
        zipcode: 'zipcode', zip: 'zipcode', postalcode: 'zipcode', status: 'status',
        emailsubject: 'emailSubject', subject: 'emailSubject', emailbody: 'emailBody', body: 'emailBody',
        latitude: 'latitude', lat: 'latitude', longitude: 'longitude', lng: 'longitude', lon: 'longitude',
      };
      let sourceRows: string[][];
      if (/\.csv$/i.test(file.name)) {
        sourceRows = this.parseCampaignLeadCsv(await file.text());
      } else {
        const excelJs = await import('exceljs');
        const workbook = new excelJs.Workbook();
        await workbook.xlsx.load(await file.arrayBuffer());
        const worksheet = workbook.worksheets[0];
        if (!worksheet) throw new Error('The workbook does not contain a worksheet.');
        sourceRows = [];
        worksheet.eachRow({ includeEmpty: true }, (row) => {
          const values: string[] = [];
          for (let column = 1; column <= row.cellCount; column++) values.push(row.getCell(column).text.trim());
          sourceRows.push(values);
        });
      }
      if (sourceRows.length < 2) throw new Error('The file must include a header row and at least one lead.');

      const columns = new Map<number, CampaignImportField>();
      const customColumns = new Map<number, string>();
      const assignedFields = new Set<CampaignImportField>();
      sourceRows[0].forEach((heading, column) => {
        const label = heading.replace(/^\uFEFF/, '').trim();
        const mapped = aliases[normalize(label)];
        if (mapped) {
          columns.set(column, mapped);
          if (assignedFields.has(mapped)) customColumns.set(column, label);
          else assignedFields.add(mapped);
        } else if (label) customColumns.set(column, label);
      });
      if (![...columns.values()].includes('name'))
        throw new Error('The file needs a Name, Company, Legal Name, or Business Name column.');

      const rows: CampaignProspectImportRow[] = [];
      sourceRows.slice(1).forEach((row) => {
        const item: Partial<CampaignProspectImportRow> = {};
        const customFields: Record<string, string> = {};
        for (const [column, field] of columns) {
          const text = (row[column] ?? '').trim();
          if (!text) continue;
          if (field === 'latitude' || field === 'longitude') {
            const number = Number(text);
            if (Number.isFinite(number)) item[field] = number;
          } else if (field === 'address' && item.address) {
            item.address = `${item.address}, ${text}`;
          } else if (!item[field]) item[field] = text;
        }
        sourceRows[0].forEach((heading, column) => {
          const label = heading.replace(/^\uFEFF/, '').trim();
          const text = (row[column] ?? '').trim();
          if (label && text) customFields[label] = text;
        });
        if (!item.name && !item.email) return;
        if (item.website && !/^https?:\/\//i.test(item.website)) item.website = `https://${item.website}`;
        rows.push({ name: item.name ?? '', type: item.type || 'Imported', email: item.email ?? '', ...item, customFields } as CampaignProspectImportRow);
      });
      if (!rows.length) throw new Error('No lead rows were found in the file.');
      if (rows.length > 2000) throw new Error('Import a maximum of 2,000 leads at a time.');

      const result = await this.campaignsApi.importProspects(rows);
      const importedRecipients: CampaignAudienceProspect[] = result.prospects.map((prospect) => ({
        id: prospect.id, displayId: prospect.displayId, name: prospect.name, type: prospect.type,
        email: prospect.email ?? '', address: prospect.address, zipcode: prospect.zipcode,
        status: prospect.status, sourceJobId: prospect.sourceJobId, customFields: prospect.customFields ?? {},
      }));
      const emailableRecipients = importedRecipients.filter((prospect) => Boolean(prospect.email));
      this.campaignRecipientPreview.update((preview) => ({
        eligibleCount: (preview?.eligibleCount ?? 0) + emailableRecipients.filter((item) => item.status === 'Queued').length,
        exclusions: preview?.exclusions ?? { invalidEmailCount: 0, unsubscribedCount: 0, alreadyEnrolledCount: 0 },
        prospects: [...(preview?.prospects ?? []).filter((item) => !emailableRecipients.some((added) => added.id === item.id)), ...emailableRecipients],
      }));
      this.campaignSelectedProspects.update((selected) => {
        const ids = new Set(selected.map((item) => item.id));
        return [...selected, ...emailableRecipients.filter((item) => item.status === 'Queued' && !ids.has(item.id)).map((item) => ({
          id: item.id, name: item.name, detail: [item.email, this.campaignProspectLocation(item)].filter(Boolean).join(' · '),
        }))];
      });
      this.selectedCampaignAudience.set('custom');
      const withoutEmail = result.nonEmailableCount ? `, ${result.nonEmailableCount} saved without email (not added to the campaign)` : '';
      this.campaignImportMessage.set(`${result.createdCount} created, ${result.existingCount} already existed, ${result.suppressedCount} suppressed, ${result.duplicateRowCount} duplicate rows skipped${withoutEmail}.`);
      const options = await this.campaignsApi.getAudienceOptions();
      this.campaignAudienceOptions.set(options);
      this.refreshProspects();
    } catch (error) {
      this.campaignImportError.set(error instanceof Error ? error.message : 'The lead file could not be imported.');
    } finally {
      this.campaignImporting.set(false);
    }
  }

  private parseCampaignLeadCsv(content: string): string[][] {
    const rows: string[][] = [];
    let row: string[] = [];
    let value = '';
    let quoted = false;
    for (let index = 0; index < content.length; index++) {
      const character = content[index];
      if (character === '"') {
        if (quoted && content[index + 1] === '"') { value += '"'; index++; }
        else quoted = !quoted;
      } else if (character === ',' && !quoted) {
        row.push(value); value = '';
      } else if ((character === '\n' || character === '\r') && !quoted) {
        if (character === '\r' && content[index + 1] === '\n') index++;
        row.push(value); value = '';
        if (row.some((cell) => cell.trim())) rows.push(row);
        row = [];
      } else value += character;
    }
    row.push(value);
    if (row.some((cell) => cell.trim())) rows.push(row);
    if (quoted) throw new Error('The CSV contains an unfinished quoted value.');
    return rows;
  }

  protected chooseCampaignAudience(type: CampaignAudienceType): void {
    if (this.selectedCampaignAudience() !== type) {
      this.selectedCampaignAudience.set(type);
      this.campaignAudiencePreview.set(null);
      this.campaignPreviewError.set('');
      if (type === 'all_eligible') {
        this.selectedCampaignCategories.set([]);
        this.expandedAudienceSection.set(null);
      }
    }
  }

  protected toggleCampaignSendingDay(bit: number): void {
    this.campaignSendingDays.update(days => days & bit ? days & ~bit : days | bit);
    this.campaignFieldChanged();
  }

  protected campaignSendingDaySelected(bit: number): boolean {
    return (this.campaignSendingDays() & bit) !== 0;
  }

  protected toggleCampaignTracking(kind: 'opens' | 'links'): void {
    if (kind === 'opens') this.campaignTrackOpens.update(value => !value);
    else if (this.campaignHasTrackableLinks()) this.campaignTrackLinks.update(value => !value);
    this.campaignFieldChanged();
  }

  protected toggleAudienceExpand(type: 'category' | 'custom', event: Event): void {
    event.stopPropagation();
    if (this.expandedAudienceSection() === type) {
      this.expandedAudienceSection.set(null);
    } else {
      this.expandedAudienceSection.set(type);
      this.selectedCampaignAudience.set(type);
      this.campaignAudiencePreview.set(null);
      this.campaignPreviewError.set('');
    }
  }

  protected chooseCampaignCategories(categories: string[]): void {
    this.selectedCampaignAudience.set('category');
    this.selectedCampaignCategories.set(categories);
    this.campaignAudiencePreview.set(null);
    this.campaignPreviewError.set('');
  }

  protected toggleCampaignCategory(category: string): void {
    const selected = this.selectedCampaignCategories();
    this.chooseCampaignCategories(
      selected.includes(category)
        ? selected.filter((value) => value !== category)
        : [...selected, category],
    );
  }

  protected campaignRecipientDeliveryStatus(recipient: CampaignRecipientStatus): string {
    if (['bounced', 'unsubscribed', 'replied'].includes(recipient.enrollmentStatus)) return recipient.enrollmentStatus;
    if (recipient.openCount > 0) return 'opened';
    if (recipient.enrollmentStatus === 'completed') return 'completed';
    if (recipient.sentCount > 0 || recipient.lastSentAt) return 'sent';
    return 'queued';
  }

  protected formatCategoryLabel(name: string): string {
    if (!name) return '';
    return name
      .replace(/_/g, ' ')
      .replace(/\b[a-z]/g, (char) => char.toUpperCase());
  }

  protected selectAllCategories(categories: { name: string }[]): void {
    const all = categories.map((c) => c.name);
    this.chooseCampaignCategories(all);
  }

  protected async searchCampaignAudience(queryValue: string): Promise<void> {
    this.campaignSearchQuery.set(queryValue);
    const query = queryValue.trim();
    const sequence = ++this.audienceSearchSequence;
    if (!query) {
      this.campaignSearchResults.set([]);
      this.campaignSearchOpen.set(false);
      return;
    }
    this.campaignSearchLoading.set(true);
    this.campaignSearchOpen.set(true);
    try {
      const page = await this.prospectsApi.getPage(1, 50, { searchField: 'all', search: query });
      if (sequence !== this.audienceSearchSequence) return;
      this.campaignSearchResults.set(page.items);
    } catch {
      if (sequence === this.audienceSearchSequence) this.campaignSearchResults.set([]);
    } finally {
      if (sequence === this.audienceSearchSequence) this.campaignSearchLoading.set(false);
    }
  }

  protected campaignProspectSelected(id: number): boolean {
    return this.campaignSelectedProspects().some((prospect) => prospect.id === id);
  }

  protected toggleCampaignRecipient(prospect: CampaignAudienceProspect): void {
    this.campaignSelectedProspects.update((selected) =>
      selected.some((item) => item.id === prospect.id)
        ? selected.filter((item) => item.id !== prospect.id)
        : [...selected, {
          id: prospect.id,
          name: prospect.name,
          detail: [prospect.email, this.campaignProspectLocation(prospect)].filter(Boolean).join(' · '),
        }],
    );
  }

  protected toggleAllCampaignRecipients(): void {
    const recipients = this.campaignFilteredRecipients();
    if (this.campaignRecipientAllSelected()) {
      const recipientIds = new Set(recipients.map((prospect) => prospect.id));
      this.campaignSelectedProspects.update((selected) => selected.filter((item) => !recipientIds.has(item.id)));
      return;
    }
    this.campaignSelectedProspects.update((selected) => {
      const selectedIds = new Set(selected.map((item) => item.id));
      return [...selected, ...recipients.filter((prospect) => !selectedIds.has(prospect.id)).map((prospect) => ({
        id: prospect.id,
        name: prospect.name,
        detail: [prospect.email, this.campaignProspectLocation(prospect)].filter(Boolean).join(' · '),
      }))];
    });
  }

  protected clearCampaignRecipientFilters(): void {
    this.campaignRecipientSearch.set('');
    this.campaignRecipientCategories.set([]);
    this.campaignRecipientLocations.set([]);
    this.campaignRecipientBatchIds.set([]);
    this.campaignRecipientStatus.set('');
    this.campaignRecipientPage.set(1);
  }

  protected campaignRecipientFilterChanged(): void {
    this.campaignRecipientPage.set(1);
  }

  protected setCampaignRecipientPage(page: number): void {
    this.campaignRecipientPage.set(Math.max(1, Math.min(page, this.campaignRecipientPageCount())));
  }

  protected setCampaignRecipientPageSize(pageSize: number): void {
    if (!this.campaignRecipientPageSizeOptions.includes(pageSize)) return;
    this.campaignRecipientPageSize.set(pageSize);
    this.campaignRecipientPage.set(1);
  }

  protected campaignProspectLocation(prospect: CampaignAudienceProspect): string {
    const parts = prospect.address?.split(',').map((part) => part.trim()).filter(Boolean) ?? [];
    if (parts.length >= 2) return parts.slice(-2).join(', ');
    return prospect.zipcode || prospect.address || '—';
  }

  protected campaignProspectBatchLabel(prospect: CampaignAudienceProspect): string {
    if (!prospect.sourceJobId) return 'Added manually';
    return this.campaignAudienceOptions()?.batches
      .find((batch) => batch.id === prospect.sourceJobId)?.name ?? 'Prospect Finder batch';
  }

  protected toggleCampaignProspect(prospect: ApiProspect): void {
    this.campaignSelectedProspects.update((selected) =>
      selected.some((item) => item.id === prospect.id)
        ? selected.filter((item) => item.id !== prospect.id)
        : [...selected, {
          id: prospect.id,
          name: prospect.name,
          detail: [prospect.email, prospect.address].filter(Boolean).join(' · '),
        }],
    );
  }

  protected removeCampaignProspect(id: number): void {
    this.campaignSelectedProspects.update((selected) => selected.filter((item) => item.id !== id));
  }

  protected async reviewCampaignAudience(nameInput?: HTMLInputElement): Promise<void> {
    if (!this.canReviewCampaignAudience() || this.campaignPreviewLoading()) return;
    if (!this.campaignName().trim()) {
      this.campaignNameRequired.set(true);
      nameInput?.reportValidity();
      nameInput?.focus();
      return;
    }
    this.campaignNameRequired.set(false);
    if (this.editingPausedCampaign()) {
      const selectedIds = new Set(this.campaignSelectedProspects().map((prospect) => prospect.id));
      this.campaignAudiencePreview.set({
        eligibleCount: selectedIds.size,
        exclusions: { invalidEmailCount: 0, unsubscribedCount: 0, alreadyEnrolledCount: 0 },
        prospects: (this.campaignRecipientPreview()?.prospects ?? []).filter((prospect) => selectedIds.has(prospect.id)),
      });
      this.campaignPreviewError.set('');
      this.campaignWizardStage.set('preview');
      return;
    }
    this.campaignPreviewLoading.set(true);
    this.campaignPreviewError.set('');
    try {
      const preview = await this.campaignsApi.previewAudience(this.campaignAudienceRequest());
      this.campaignAudiencePreview.set(preview);
      this.campaignWizardStage.set('preview');
    } catch (error) {
      this.campaignPreviewError.set(
        error instanceof Error
          ? error.message
          : 'The audience preview could not be created. Review your choices and try again.',
      );
    } finally {
      this.campaignPreviewLoading.set(false);
    }
  }

  protected async editCampaignAudience(): Promise<void> {
    if (this.editingExistingCampaign()) {
      this.campaignWizardStage.set('audience');
      this.campaignPreviewError.set('');
      return;
    }
    const id = this.campaignId();
    if (id !== null) {
      try {
        await this.campaignsApi.delete(id);
        this.campaignId.set(null);
      } catch {
        this.showToast('The draft could not be reset. Try again.');
        return;
      }
    }
    this.campaignWizardStage.set('audience');
    this.campaignPreviewError.set('');
  }

  protected async confirmCampaignAudience(): Promise<void> {
    if (!this.campaignAudiencePreview()?.eligibleCount) return;
    this.campaignWizardStage.set('confirmed');
    if (this.editingExistingCampaign()) {
      await this.saveCampaignDraft();
      return;
    }
    this.campaignSteps.set([this.newCampaignStep(1)]);
    this.selectedCampaignStepIndex.set(0);
    try {
      const mailboxes = this.campaignMailboxOptions(await this.mailboxesApi.list(true));
      const connectedMailboxes = mailboxes.filter((mailbox) => !mailbox.unavailable);
      this.campaignMailboxes.set(mailboxes);
      if (!this.tenantContext.current()?.isSuperAdmin && connectedMailboxes[0])
        this.campaignDailySendLimit.set(Math.min(this.campaignDailySendLimit(), connectedMailboxes[0].companyDailySendingLimit));
      this.setCampaignMailboxIds(connectedMailboxes[0] ? [connectedMailboxes[0].id] : []);
      if (connectedMailboxes.length) await this.saveCampaignDraft();
      else this.showToast('Connect a sending mailbox before saving this campaign.');
    } catch (error) {
      this.showToast(
        error instanceof Error ? error.message : 'Connected mailboxes could not be loaded.',
      );
    }
  }

  protected selectCampaignStep(index: number): void {
    this.selectedCampaignStepIndex.set(index);
    this.campaignTestMessage.set('');
  }

  protected addCampaignStep(): void {
    if (this.campaignSteps().length >= 5) return;
    this.campaignSteps.update((steps) => [...steps, this.newCampaignStep(steps.length + 1)]);
    this.selectedCampaignStepIndex.set(this.campaignSteps().length - 1);
    this.scheduleCampaignSave();
  }

  protected duplicateCampaignStep(): void {
    const selected = this.selectedCampaignStep();
    if (!selected || this.campaignSteps().length >= 5) return;
    const copy: CampaignEditorStep = {
      ...selected,
      id: undefined,
      position: undefined,
      clientId: this.campaignStepSequence++,
      subject: `${selected.subject} (copy)`,
    };
    this.campaignSteps.update((steps) => {
      const next = [...steps];
      next.splice(this.selectedCampaignStepIndex() + 1, 0, copy);
      return next;
    });
    this.selectedCampaignStepIndex.update((index) => index + 1);
    this.scheduleCampaignSave();
  }

  protected moveCampaignStep(direction: -1 | 1): void {
    const index = this.selectedCampaignStepIndex();
    const target = index + direction;
    if (target < 0 || target >= this.campaignSteps().length) return;
    this.campaignSteps.update((steps) => {
      const next = [...steps];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
    this.selectedCampaignStepIndex.set(target);
    this.scheduleCampaignSave();
  }

  protected removeCampaignStep(index = this.selectedCampaignStepIndex()): void {
    if (this.campaignSteps().length === 1) return;
    this.campaignSteps.update((steps) => steps.filter((_, stepIndex) => stepIndex !== index));
    const selectedIndex = this.selectedCampaignStepIndex();
    this.selectedCampaignStepIndex.set(
      selectedIndex > index ? selectedIndex - 1 : Math.min(selectedIndex, this.campaignSteps().length - 1),
    );
    this.syncCampaignLinkTracking();
    this.scheduleCampaignSave();
  }

  protected updateCampaignStep(patch: Partial<CampaignEditorStep>): void {
    const index = this.selectedCampaignStepIndex();
    this.campaignSteps.update((steps) =>
      steps.map((step, stepIndex) => (stepIndex === index ? { ...step, ...patch } : step)),
    );
    if (patch.htmlBody !== undefined) this.syncCampaignLinkTracking();
    this.scheduleCampaignSave();
  }

  protected updateCampaignBody(value: string): void {
    this.updateCampaignStep({ htmlBody: value, plainTextBody: this.htmlToPlainText(value) });
  }

  protected sortManagedCampaignRecipients(field: CampaignAnalyticsSort): void {
    if (this.managedCampaignSort() === field)
      this.managedCampaignSortDirection.update(direction => direction === 'asc' ? 'desc' : 'asc');
    else { this.managedCampaignSort.set(field); this.managedCampaignSortDirection.set('asc'); }
  }

  protected managedCampaignSortMark(field: CampaignAnalyticsSort): string {
    return this.managedCampaignSort() !== field ? '↕' : this.managedCampaignSortDirection() === 'asc' ? '↑' : '↓';
  }

  protected formatCampaignTimestamp(value: string): string {
    const timeZone = this.managedCampaignDetails()?.sendingTimezone ?? this.campaignSendingTimezone();
    return new Intl.DateTimeFormat('en-US', { timeZone, month: 'short', day: '2-digit', year: 'numeric',
      hour: 'numeric', minute: '2-digit', timeZoneName: 'short' }).format(new Date(value));
  }

  protected updateCampaignTimezone(value: string): void {
    this.campaignSendingTimezone.set(value);
    localStorage.setItem('pulse.display-timezone', value);
    this.campaignFieldChanged();
  }

  protected updateCampaignPlainBody(value: string): void {
    this.updateCampaignStep({ plainTextBody: value, htmlBody: campaignPlainTextToHtml(value) });
  }

  protected updateCampaignVisualBody(editor: HTMLDivElement): void {
    this.updateCampaignBody(campaignPastedHtml(editor.innerHTML));
  }

  protected captureCampaignVisualSelection(editor: HTMLDivElement): void {
    const selection = window.getSelection();
    if (!selection?.rangeCount) return;
    const range = selection.getRangeAt(0);
    if (editor.contains(range.commonAncestorContainer))
      this.campaignVisualSelection = range.cloneRange();
  }

  private restoreCampaignVisualSelection(editor: HTMLDivElement): Selection | null {
    editor.focus();
    const selection = window.getSelection();
    if (!selection || !this.campaignVisualSelection) return selection;
    selection.removeAllRanges();
    selection.addRange(this.campaignVisualSelection);
    return selection;
  }

  protected pasteCampaignVisualBody(event: ClipboardEvent, editor: HTMLDivElement): void {
    const clipboard = event.clipboardData;
    if (!clipboard) return;
    event.preventDefault();
    const html = clipboard.getData('text/html');
    const insertion = html ? campaignPastedHtml(html)
      : campaignPlainTextToHtml(clipboard.getData('text/plain'));
    document.execCommand('insertHTML', false, insertion);
    this.updateCampaignVisualBody(editor);
  }

  protected setCampaignEditorMode(mode: CampaignEditorMode): void {
    this.campaignEditorMode.set(mode);
    this.campaignPreviewMode.set('edit');
    this.campaignVariableMenuOpen.set(false);
  }

  protected pasteCampaignBody(event: ClipboardEvent, editor: HTMLTextAreaElement): void {
    const clipboard=event.clipboardData;
    if(!clipboard)return;
    event.preventDefault();
    const pastedHtml=clipboard.getData('text/html');
    const insertion=pastedHtml
      ? campaignPastedHtml(pastedHtml)
      : campaignPlainTextToHtml(clipboard.getData('text/plain'));
    const start=editor.selectionStart; const end=editor.selectionEnd;
    this.updateCampaignBody(`${editor.value.slice(0,start)}${insertion}${editor.value.slice(end)}`);
    this.restoreCampaignEditor(editor,start+insertion.length,start+insertion.length);
  }

  protected insertCampaignLineBreak(event: Event, editor: HTMLTextAreaElement): void {
    event.preventDefault();
    const insertion='<br>\n';
    const start=editor.selectionStart; const end=editor.selectionEnd;
    this.updateCampaignBody(`${editor.value.slice(0,start)}${insertion}${editor.value.slice(end)}`);
    this.restoreCampaignEditor(editor,start+insertion.length,start+insertion.length);
  }

  protected setCampaignPreviewMode(mode: CampaignPreviewMode): void {
    if (this.campaignPreviewMode() === mode && mode !== 'edit') {
      this.campaignPreviewMode.set('edit');
    } else {
      this.campaignPreviewMode.set(mode);
    }
  }

  protected formatCampaignBody(editor: HTMLTextAreaElement | HTMLDivElement | undefined, tag: 'strong' | 'em' | 'u'): void {
    if (this.campaignEditorMode() === 'plain' && editor instanceof HTMLDivElement) {
      this.restoreCampaignVisualSelection(editor);
      document.execCommand(tag === 'strong' ? 'bold' : tag === 'em' ? 'italic' : 'underline');
      this.updateCampaignVisualBody(editor);
      this.captureCampaignVisualSelection(editor);
      return;
    }
    if (!(editor instanceof HTMLTextAreaElement)) return;
    const value = editor?.value ?? this.selectedCampaignStep()?.htmlBody ?? '';
    const start = editor?.selectionStart ?? value.length;
    const end = editor?.selectionEnd ?? start;
    const prefix = `<${tag}>`; const suffix = `</${tag}>`;
    this.updateCampaignBody(`${value.slice(0, start)}${prefix}${value.slice(start, end)}${suffix}${value.slice(end)}`);
    this.restoreCampaignEditor(editor, start + prefix.length, end + prefix.length);
  }

  protected insertCampaignToken(editor: HTMLTextAreaElement | HTMLDivElement | undefined, token: string): void {
    if (this.campaignEditorMode() === 'plain' && editor instanceof HTMLDivElement) {
      this.restoreCampaignVisualSelection(editor);
      document.execCommand('insertText', false, token);
      this.updateCampaignVisualBody(editor);
      this.captureCampaignVisualSelection(editor);
      this.campaignVariableMenuOpen.set(false);
      return;
    }
    if (!(editor instanceof HTMLTextAreaElement)) return;
    const plain = this.campaignEditorMode() === 'plain';
    const step = this.selectedCampaignStep();
    const value = editor?.value ?? (plain ? step?.plainTextBody : step?.htmlBody) ?? '';
    const start = editor?.selectionStart ?? value.length;
    const end = editor?.selectionEnd ?? start;
    const next = `${value.slice(0, start)}${token}${value.slice(end)}`;
    if (plain) this.updateCampaignPlainBody(next); else this.updateCampaignBody(next);
    this.campaignVariableMenuOpen.set(false);
    this.restoreCampaignEditor(editor, start + token.length, start + token.length);
  }

  private restoreCampaignEditor(editor: HTMLTextAreaElement | undefined, start: number, end: number): void {
    this.campaignPreviewMode.set('edit');
    queueMicrotask(() => {
      const target = editor?.isConnected ? editor : document.querySelector<HTMLTextAreaElement>('.campaign-studio-textarea');
      target?.focus(); target?.setSelectionRange(start, end);
    });
  }

  protected openCampaignLink(editor: HTMLTextAreaElement | HTMLDivElement | undefined): void {
    if (this.campaignEditorMode() === 'plain' && editor instanceof HTMLDivElement) {
      const selection = this.restoreCampaignVisualSelection(editor);
      this.campaignVisualLinkSelection = selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : null;
      this.campaignLinkText.set(selection?.toString() ?? '');
      this.campaignLinkUrl.set('https://');
      this.campaignLinkError.set('');
      this.campaignLinkOpen.set(true);
      queueMicrotask(() => document.getElementById('campaign-link-url')?.focus());
      return;
    }
    if (!(editor instanceof HTMLTextAreaElement)) return;
    const value = editor?.value ?? this.selectedCampaignStep()?.htmlBody ?? '';
    const start = editor?.selectionStart ?? value.length;
    const end = editor?.selectionEnd ?? start;
    this.campaignLinkSelection = { start, end };
    this.campaignLinkText.set(value.slice(start, end).replace(/<[^>]+>/g, ''));
    this.campaignLinkUrl.set('https://');
    this.campaignLinkError.set('');
    this.campaignLinkOpen.set(true);
    queueMicrotask(() => document.getElementById('campaign-link-url')?.focus());
  }

  protected cancelCampaignLink(): void {
    this.campaignLinkOpen.set(false);
    this.campaignLinkError.set('');
  }

  protected insertCampaignLink(editor: HTMLTextAreaElement | HTMLDivElement | undefined): void {
    const rawUrl = this.campaignLinkUrl().trim();
    let url: URL;
    try {
      url = new URL(rawUrl);
      if (url.protocol !== 'http:' && url.protocol !== 'https:') throw new Error();
    } catch {
      this.campaignLinkError.set('Enter a complete HTTP or HTTPS URL.');
      return;
    }
    if (this.campaignEditorMode() === 'plain' && editor instanceof HTMLDivElement) {
      editor.focus();
      const selection = window.getSelection();
      if (selection && this.campaignVisualLinkSelection) {
        selection.removeAllRanges();
        selection.addRange(this.campaignVisualLinkSelection);
      }
      const label = this.campaignLinkText().trim() || url.hostname;
      const hasSelection = !!selection?.toString();
      if (hasSelection) document.execCommand('createLink', false, url.href);
      else document.execCommand('insertHTML', false,
        `<a href="${this.escapeCampaignHtml(url.href)}">${this.escapeCampaignHtml(label)}</a>`);
      this.updateCampaignVisualBody(editor);
      this.campaignVisualLinkSelection = null;
      this.campaignLinkOpen.set(false);
      this.campaignLinkError.set('');
      return;
    }
    if (!(editor instanceof HTMLTextAreaElement)) return;
    const value = editor.value;
    const { start, end } = this.campaignLinkSelection;
    const label = this.campaignLinkText().trim() || url.hostname;
    const link = `<a href="${this.escapeCampaignHtml(url.href)}">${this.escapeCampaignHtml(label)}</a>`;
    this.updateCampaignBody(`${value.slice(0, start)}${link}${value.slice(end)}`);
    this.campaignLinkOpen.set(false);
    this.campaignLinkError.set('');
    this.restoreCampaignEditor(editor, start + link.length, start + link.length);
  }

  private escapeCampaignHtml(value: string): string {
    return value.replace(/[&<>"']/g, (character) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]!);
  }

  protected setCampaignDailySendLimit(value: number): void {
    const maximum = this.campaignDailySendLimitMaximum();
    const normalized = Number.isFinite(value) ? Math.trunc(value) : 1;
    this.campaignDailySendLimit.set(maximum ? Math.min(maximum, Math.max(1, normalized)) : 1);
    this.campaignFieldChanged();
  }

  protected setCampaignMailboxIds(mailboxIds: string[]): void {
    this.campaignMailboxIds.set(this.availableCampaignMailboxIds(mailboxIds, this.campaignMailboxes()));
    const maximum = this.campaignDailySendLimitMaximum();
    if (maximum && this.campaignDailySendLimit() > maximum)
      this.campaignDailySendLimit.set(maximum);
    this.campaignFieldChanged();
  }

  protected campaignFieldChanged(): void {
    this.scheduleCampaignSave();
  }

  protected async saveCampaignDraft(): Promise<boolean> {
    const mailboxIds = this.campaignMailboxIds();
    const name = this.campaignName().trim();
    if (!mailboxIds.length || !name || !this.campaignStepsReady() || this.campaignDailySendLimitInvalid()) return false;
    if (this.campaignSaveTimer) clearTimeout(this.campaignSaveTimer);
    this.campaignSaveState.set('saving');
    try {
      let id = this.campaignId();
      if (id === null) {
        const created = await this.campaignsApi.create({
          name,
          mailboxIds,
          sendingTimezone: this.campaignSendingTimezone(),
          sendingDays: this.campaignSendingDays(),
          sendingStartTime: this.campaignSendingStartTime(),
          sendingEndTime: this.campaignSendingEndTime(),
          dailySendLimit: this.campaignDailySendLimit(),
          minSendIntervalSeconds: this.campaignMinSendIntervalSeconds(),
          trackOpens: this.campaignTrackOpens(),
          trackLinks: this.campaignTrackLinks(),
          audience: this.campaignAudienceRequest(),
        });
        id = created.id;
        this.campaignId.set(id);
      }
      await this.campaignsApi.update(id, {
        name,
        mailboxIds,
        sendingTimezone: this.campaignSendingTimezone(),
        sendingDays: this.campaignSendingDays(),
        sendingStartTime: this.campaignSendingStartTime(),
        sendingEndTime: this.campaignSendingEndTime(),
        dailySendLimit: this.campaignDailySendLimit(),
        minSendIntervalSeconds: this.campaignMinSendIntervalSeconds(),
        trackOpens: this.campaignTrackOpens(),
        trackLinks: this.campaignTrackLinks(),
        audience: this.campaignAudienceRequest(),
        steps: this.campaignSteps().map((step) => ({
          delayMinutes: this.campaignDelayMinutes(step),
          delayMode: step.delayMode,
          delayMaxMinutes: step.delayMode === 'random'
            ? Math.max(this.campaignDelayMinutes(step), Math.round(step.delayMaxValue * (step.delayUnit === 'hours' ? 60 : 1440)))
            : null,
          sendTimeStart: step.delayMode === 'fixed_time' || step.delayMode === 'random_time' ? step.sendTimeStart : null,
          sendTimeEnd: step.delayMode === 'fixed_time' ? step.sendTimeStart : step.delayMode === 'random_time' ? step.sendTimeEnd : null,
          subject: step.subject.trim(),
          htmlBody: step.htmlBody,
          plainTextBody: step.plainTextBody,
        })),
      });
      this.campaignSaveState.set('saved');
      return true;
    } catch (error) {
      this.campaignSaveState.set('error');
      this.showToast(
        error instanceof Error ? error.message : 'The campaign draft could not be saved.',
      );
      return false;
    }
  }

  protected async sendCampaignTest(): Promise<void> {
    if (this.campaignTestSending()) return;
    this.campaignTestSending.set(true);
    this.campaignTestMessage.set('');
    try {
      const id = this.campaignId();
      if (id === null) {
        this.campaignTestMessage.set('Save the campaign draft before sending a test.');
        return;
      }
      if (!await this.saveCampaignDraft()) {
        this.campaignTestMessage.set('Save the latest email changes before sending a test.');
        return;
      }
      await this.campaignsApi.sendTest(
        id,
        this.campaignTestEmail().trim(),
        this.selectedCampaignStepIndex() + 1,
      );
      this.campaignTestMessage.set('Test email sent.');
    } catch (error) {
      this.campaignTestMessage.set(
        error instanceof Error ? error.message : 'The test email could not be sent.',
      );
    } finally {
      this.campaignTestSending.set(false);
    }
  }

  protected reviewCampaignLaunch(): void {
    this.campaignLaunchError.set('');
    this.campaignWizardStage.set('settings');
  }

  protected async reviewCampaignSettings(): Promise<void> {
    if (!this.availableSelectedCampaignMailboxes().length) {
      this.showToast('Reconnect or choose at least one connected sending mailbox before reviewing the campaign.');
      return;
    }
    if (this.campaignScheduledStartError()) {
      this.showToast(this.campaignScheduledStartError());
      return;
    }
    if (!await this.saveCampaignDraft() || this.campaignId() === null) return;
    this.campaignLaunchError.set('');
    this.campaignWizardStage.set('launch');
  }

  protected async launchCampaign(): Promise<void> {
    const id = this.campaignId();
    if (id === null || this.campaignLaunchLoading()) return;
    this.campaignLaunchLoading.set(true);
    this.campaignLaunchError.set('');
    try {
      this.campaignLaunchResult.set(await this.campaignsApi.launch(id, {
        mode: this.campaignStartMode(),
        ...(this.campaignStartMode() === 'scheduled' ? {
          startDate: this.campaignScheduledDate(),
          startTime: this.campaignScheduledTime(),
        } : {}),
      }));
    } catch (error) {
      this.campaignLaunchError.set(
        error instanceof Error ? error.message : 'The campaign could not be launched.',
      );
    } finally {
      this.campaignLaunchLoading.set(false);
    }
  }

  protected backToCampaignSequence(): void {
    this.campaignLaunchError.set('');
    this.campaignWizardStage.set('confirmed');
  }

  protected backToCampaignSettings(): void {
    this.campaignLaunchError.set('');
    this.campaignWizardStage.set('settings');
  }

  protected finishCampaignLaunch(): void {
    this.closeCampaignWizard();
  }

  protected setCampaignCustomCreatedFrom(value: Date | null): void {
    this.campaignCustomCreatedFrom.set(value ? this.campaignDateKey(value) : '');
  }

  protected setCampaignCustomCreatedTo(value: Date | null): void {
    this.campaignCustomCreatedTo.set(value ? this.campaignDateKey(value) : '');
  }

  protected requestCloseCampaignWizard(): void {
    if (!this.campaignWizardOpen()) return;
    this.closeCampaignSelectOverlays();
    if (this.editingCompletedCampaignSourceId() !== null) {
      this.closeCampaignWizard();
      return;
    }
    if (this.campaignLaunchResult()) {
      this.closeCampaignWizard();
      return;
    }
    if (this.campaignAudienceDirty()) {
      this.campaignDiscardOpen.set(true);
      return;
    }
    this.closeCampaignWizard();
  }

  protected keepCampaignDraft(): void {
    this.campaignDiscardOpen.set(false);
    void this.saveCampaignDraft().finally(() => this.closeCampaignWizard());
  }

  protected continueEditingCampaign(): void {
    this.campaignDiscardOpen.set(false);
  }

  protected async discardCampaignDraft(): Promise<void> {
    this.campaignDiscardOpen.set(false);
    if (this.editingExistingCampaign()) {
      this.closeCampaignWizard();
      return;
    }
    const id = this.campaignId();
    if (id !== null) {
      try {
        await this.campaignsApi.delete(id);
      } catch {
        this.showToast('The saved draft could not be discarded.');
        return;
      }
    }
    this.closeCampaignWizard();
  }

  private campaignAudienceRequest(): CampaignAudienceRequest {
    return {
      audienceType: 'custom',
      filters: { prospectIds: this.campaignSelectedProspects().map((item) => item.id) },
    };
  }

  private campaignDateKey(value: Date): string {
    const year = value.getFullYear();
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
  }

  private campaignTimeValue(value: string): Date {
    const [hours, minutes] = value.split(':').map(Number);
    const date = new Date();
    date.setHours(hours || 0, minutes || 0, 0, 0);
    return date;
  }

  private campaignTimeKey(value: Date | null): string {
    if (!value) return '';
    return `${String(value.getHours()).padStart(2, '0')}:${String(value.getMinutes()).padStart(2, '0')}`;
  }

  private parseCampaignDateKey(value: string): Date | null {
    const [year, month, day] = value.split('-').map(Number);
    if (!year || !month || !day) return null;
    const date = new Date(year, month - 1, day);
    date.setHours(0, 0, 0, 0);
    return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day
      ? date
      : null;
  }

  private newCampaignStep(position: number): CampaignEditorStep {
    return {
      clientId: this.campaignStepSequence++,
      delayValue: position === 1 ? 0 : 2,
      delayUnit: position === 1 ? 'hours' : 'days',
      delayMode: 'fixed',
      delayMaxValue: position === 1 ? 0 : 4,
      sendTimeStart: '10:00',
      sendTimeEnd: '11:00',
      delayMinutes: position === 1 ? 0 : 2880,
      subject: position === 1 ? 'A quick idea for {{company}}' : `Following up · Email ${position}`,
      htmlBody:
        position === 1
          ? '<p>Hi {{name}},</p><p>I wanted to share an idea that may help {{company}}.</p>'
          : '<p>Hi {{name}},</p><p>I wanted to follow up on my previous email.</p>',
      plainTextBody:
        position === 1
          ? 'Hi {{name}},\n\nI wanted to share an idea that may help {{company}}.'
          : 'Hi {{name}},\n\nI wanted to follow up on my previous email.',
    };
  }

  private campaignEditorStep(step: CampaignStep): CampaignEditorStep {
    const useDays = step.delayMinutes >= 1440 && step.delayMinutes % 1440 === 0;
    const unit: CampaignDelayUnit = useDays ? 'days' : 'hours';
    const divisor = useDays ? 1440 : 60;
    return { ...step, clientId: this.campaignStepSequence++, delayValue: step.delayMinutes / divisor,
      delayUnit: unit, delayMode: step.delayMode ?? 'fixed',
      delayMaxValue: (step.delayMaxMinutes ?? step.delayMinutes) / divisor,
      sendTimeStart: step.sendTimeStart ?? '10:00', sendTimeEnd: step.sendTimeEnd ?? step.sendTimeStart ?? '11:00' };
  }

  private campaignDelayMinutes(step: CampaignEditorStep): number {
    const multiplier = step.delayUnit === 'hours' ? 60 : 1440;
    return Math.max(0, Math.round(step.delayValue * multiplier));
  }

  protected campaignDelaySummary(step: CampaignEditorStep): string {
    const unit = step.delayUnit === 'business_days' ? 'biz days' : step.delayUnit;
    if (step.delayMode === 'random') return `${step.delayValue}–${step.delayMaxValue} ${unit}`;
    if (step.delayMode === 'fixed_time') return `${step.delayValue} ${unit}, then ${step.sendTimeStart}`;
    if (step.delayMode === 'random_time') return `${step.delayValue} ${unit}, ${step.sendTimeStart}–${step.sendTimeEnd}`;
    return `${step.delayValue} ${unit}`;
  }

  protected campaignDelayTriggerLabel(step: CampaignEditorStep): string {
    const unitLabel = this.campaignDelayUnits.find((unit) => unit.value === step.delayUnit)?.label.toLowerCase() ?? 'days';
    const unit = step.delayValue === 1 ? unitLabel.replace(/s$/, '') : unitLabel;
    if (step.delayMode === 'random') return `${step.delayValue}–${step.delayMaxValue} ${unitLabel} after previous email`;
    if (step.delayMode === 'fixed_time') return `${step.delayValue} ${unit} later at ${step.sendTimeStart}`;
    if (step.delayMode === 'random_time') return `${step.delayValue} ${unit} later, ${step.sendTimeStart}–${step.sendTimeEnd}`;
    return `${step.delayValue} ${unit} after previous email`;
  }

  protected campaignDelayModeTitle(mode: CampaignDelayMode): string {
    return ({ fixed: 'Exact delay', random: 'Flexible delay', fixed_time: 'Specific time', random_time: 'Time window' })[mode];
  }

  protected campaignDelayModeDescription(mode: CampaignDelayMode): string {
    return ({
      fixed: 'Send after one exact wait.',
      random: 'Vary the wait within a range.',
      fixed_time: 'Wait, then send at one time.',
      random_time: 'Wait, then send during a time window.',
    })[mode];
  }

  protected closeCampaignDelayEditor(event: Event): void {
    (event.currentTarget as HTMLElement).closest('details')?.removeAttribute('open');
  }

  protected updateCampaignDelayMode(mode: CampaignDelayMode): void {
    const step = this.selectedCampaignStep();
    if (!step) return;
    this.updateCampaignStep({
      delayMode: mode,
      delayMaxValue: Math.max(step.delayValue, step.delayMaxValue),
      sendTimeStart: step.sendTimeStart || '10:00',
      sendTimeEnd: step.sendTimeEnd > step.sendTimeStart ? step.sendTimeEnd : '11:00',
    });
  }

  private buildCampaignTimezoneOptions(): { label: string; value: string }[] {
    const browserZone = this.campaignSendingTimezone();
    const supportedValuesOf = (Intl as typeof Intl & {
      supportedValuesOf?: (key: 'timeZone') => string[];
    }).supportedValuesOf;
    const zones = supportedValuesOf ? supportedValuesOf('timeZone') : [browserZone, 'UTC'];
    return [...new Set([browserZone, 'UTC', ...zones])]
      .sort((left, right) => left.localeCompare(right))
      .map((value) => ({ label: `${this.campaignTimezoneOffset(value)} · ${value}`, value }));
  }

  private campaignTimezoneOffset(timeZone: string): string {
    try {
      const offset = new Intl.DateTimeFormat('en-US', {
        timeZone,
        timeZoneName: 'longOffset',
      }).formatToParts(new Date()).find((part) => part.type === 'timeZoneName')?.value;
      return offset?.replace('GMT', 'UTC') ?? 'UTC';
    } catch {
      return 'UTC';
    }
  }

  private campaignStepsReady(): boolean {
    return this.campaignSteps().every(
      (step) => step.subject.trim() && step.htmlBody.trim() && step.plainTextBody.trim()
        && step.delayValue >= 0 && step.delayValue <= 90
        && (step.delayMode !== 'random' || step.delayMaxValue >= step.delayValue && step.delayMaxValue <= 90)
        && (step.delayMode !== 'fixed_time' || !!step.sendTimeStart)
        && (step.delayMode !== 'random_time' || !!step.sendTimeStart && step.sendTimeEnd > step.sendTimeStart),
    );
  }

  private syncCampaignLinkTracking(): void {
    const hasLinks = this.campaignHasTrackableLinks();
    if (this.campaignTrackLinks() !== hasLinks) this.campaignTrackLinks.set(hasLinks);
  }

  private htmlToPlainText(value: string): string {
    return campaignHtmlToPlainText(value);
  }

  private scheduleCampaignSave(): void {
    this.campaignSaveState.set('idle');
    if (this.campaignSaveTimer) clearTimeout(this.campaignSaveTimer);
    this.campaignSaveTimer = setTimeout(() => void this.saveCampaignDraft(), 700);
  }

  private availableCampaignMailboxIds(ids: string[], mailboxes: ConnectedMailbox[]): string[] {
    const connectedIds = new Set(
      mailboxes.filter((mailbox) => mailbox.status === 'connected').map((mailbox) => mailbox.id),
    );
    return ids.filter((id) => connectedIds.has(id));
  }

  private presentCampaignMailboxIds(ids: string[], mailboxes: ConnectedMailbox[]): string[] {
    const presentIds = new Set(mailboxes.map((mailbox) => mailbox.id));
    return ids.filter((id) => presentIds.has(id));
  }

  protected campaignMailboxStatusLabel(mailbox: ConnectedMailbox): string {
    return mailbox.connectivityStatus === 'connected' ? 'Connected' : 'Disconnected';
  }

  private campaignMailboxOptions(mailboxes: ConnectedMailbox[]): CampaignMailboxOption[] {
    return mailboxes.map((mailbox) => ({
      ...mailbox,
      unavailable: mailbox.status !== 'connected' || mailbox.connectivityStatus !== 'connected',
    }));
  }

  private closeCampaignWizard(): void {
    this.closeCampaignSelectOverlays();
    ++this.audienceLoadSequence;
    if (this.campaignSaveTimer) clearTimeout(this.campaignSaveTimer);
    this.campaignWizardOpen.set(false);
    this.resetCampaignWizard();
    if (this.campaignsOnly) {
      queueMicrotask(() => void this.openCampaignManager(null));
      return;
    }
    queueMicrotask(() => this.campaignTrigger?.focus());
  }

  private resetCampaignWizard(): void {
    this.campaignWizardStage.set('name');
    this.editingExistingCampaign.set(false);
    this.editingCompletedCampaignSourceId.set(null);
    this.editingPausedCampaign.set(false);
    this.campaignDiscardOpen.set(false);
    this.campaignAudienceOptions.set(null);
    this.campaignRecipientPreview.set(null);
    this.campaignRecipientSearch.set('');
    this.campaignRecipientCategories.set([]);
    this.campaignRecipientLocations.set([]);
    this.campaignRecipientBatchIds.set([]);
    this.campaignRecipientStatus.set('');
    this.campaignRecipientSort.set('name');
    this.campaignRecipientPage.set(1);
    this.campaignRecipientPageSize.set(10);
    this.campaignAudienceError.set('');
    this.selectedCampaignAudience.set(null);
    this.expandedAudienceSection.set(null);
    this.selectedCampaignCategories.set([]);
    this.campaignSearchQuery.set('');
    this.campaignSelectedProspects.set([]);
    this.campaignSearchResults.set([]);
    this.campaignSearchLoading.set(false);
    this.campaignSearchOpen.set(false);
    this.campaignCustomCreatedFrom.set('');
    this.campaignCustomCreatedTo.set('');
    this.campaignAudiencePreview.set(null);
    this.campaignPreviewError.set('');
    this.campaignPreviewLoading.set(false);
    this.campaignId.set(null);
    this.campaignName.set('');
    this.campaignNameRequired.set(false);
    this.campaignMailboxes.set([]);
    this.campaignMailboxIds.set([]);
    this.campaignStartMode.set('now');
    this.campaignScheduledDate.set('');
    this.campaignScheduledTime.set('09:00');
    this.campaignSendingDays.set(31);
    this.campaignSendingStartTime.set('09:00');
    this.campaignSendingEndTime.set('17:00');
    this.campaignDailySendLimit.set(50);
    this.campaignUsedToday.set(0);
    this.campaignMinSendIntervalSeconds.set(60);
    this.campaignTrackOpens.set(false);
    this.campaignTrackLinks.set(false);
    this.campaignLinkOpen.set(false);
    this.campaignLinkText.set('');
    this.campaignLinkUrl.set('https://');
    this.campaignLinkError.set('');
    this.campaignSteps.set([]);
    this.selectedCampaignStepIndex.set(0);
    this.campaignPreviewMode.set('edit');
    this.campaignEditorMode.set('plain');
    this.campaignVariableMenuOpen.set(false);
    this.campaignSaveState.set('idle');
    this.campaignTestEmail.set('');
    this.campaignTestMessage.set('');
    this.campaignTestSending.set(false);
    this.campaignLaunchLoading.set(false);
    this.campaignLaunchError.set('');
    this.campaignLaunchResult.set(null);
  }
}
