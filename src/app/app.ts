import { CommonModule } from '@angular/common';
import { CdkTrapFocus } from '@angular/cdk/a11y';
import {
  Component,
  DestroyRef,
  HostListener,
  NgZone,
  ViewEncapsulation,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { DatePickerModule } from 'primeng/datepicker';
import { SelectModule } from 'primeng/select';
import {
  ActivityLogRecord,
  ActivityLogsService,
  ScraperRunActivity,
} from './activity-logs.service';
import { AuthService, AuthUser } from './auth.service';
import {
  BackgroundServicesConfiguration,
  BackgroundServicesService,
} from './background-services.service';
import { ApiLiveFeedRecord, LiveFeedService } from './live-feed.service';
import { DndEmail, DndEmailsService } from './dnd-emails.service';
import { LeadPulseEvent, LeadPulseService, LeadSearchJobProgressEvent } from './lead-pulse.service';
import {
  LeadChatMessageRequest,
  LeadChatConversationResponse,
  LeadChatConversationSummaryResponse,
  LeadChatJobResponse,
  LeadChatQuotaResponse,
  LeadChatRequestError,
  LeadChatService,
  StructuredLeadRequest,
} from './lead-chat.service';
import { Offer, OffersService } from './offers.service';
import {
  ApiProspect,
  OverviewActivity,
  OverviewProspect,
  OverviewRanking,
  ProspectMapPoint,
  ProspectOverviewResponse,
  ProspectDateFilters,
  ProspectsPage,
  ProspectsService,
} from './prospects.service';
import { CampaignSummary, CampaignsService, DailyEmailUsage } from './campaigns.service';
import { ApiWorkspaceUser, WorkspaceUsersService } from './workspace-users.service';
import { CompanySummary, TenantContextService } from './tenant-context.service';
import {
  ConnectedMailbox,
  ConnectedMailboxesService,
  MailboxMessage,
  MailboxMessageSummary,
  MailboxRequestError,
} from './mailboxes.service';
import { InboxTab } from './tabs/inbox/inbox';
import { OverviewTab } from './tabs/overview/overview';
import { LiveFeedTab } from './tabs/live-feed/live-feed';
import { DndEmailsTab } from './tabs/dnd-emails/dnd-emails';
import { OffersTab as OffersTabComponent } from './tabs/offers/offers';
import { ProspectsTab } from './tabs/prospects/prospects';
import { WebsiteLeadsTab } from './tabs/website-leads/website-leads';
import { WebsiteLeadsService } from './website-leads.service';
import { CampaignsTab } from './tabs/campaigns/campaigns';
import { ScraperTabComponent } from './tabs/scraper/scraper';
import { ActivityLogsTab } from './tabs/activity-logs/activity-logs';
import { SettingsTab as SettingsTabComponent } from './tabs/settings/settings';
import { EcButtonDirective } from './shared/ui/button';
import { AppNotification, NotificationsService } from './notifications.service';

type Page =
  | 'overview'
  | 'live-feed'
  | 'prospects'
  | 'website-leads'
  | 'campaigns'
  | 'dnd-emails'
  | 'offers'
  | 'inbox-placement'
  | 'scraper'
  | 'activity-logs'
  | 'settings';
type ScraperTab = 'single' | 'bulk' | 'scheduled';
type LeadChatRole = 'user' | 'assistant';
type LeadChatState =
  | 'fresh'
  | 'collecting'
  | 'awaiting_confirmation'
  | 'job_created'
  | 'completed'
  | 'partially_completed'
  | 'failed'
  | 'cancelled'
  | 'expired';
type ProspectStatus = string;
type LeadSearchField = 'all' | 'id' | 'name' | 'type' | 'zipcode' | 'status' | 'email';
type LiveFeedSearchField = Exclude<LeadSearchField, 'all' | 'email'>;
type UserRole = 'Super Admin' | 'Admin' | 'User';
type UserAccountStatus = 'Active' | 'Pending' | 'Suspended' | 'Locked';
type UserModule =
  | 'Live Feed'
  | 'Overview'
  | 'Prospects'
  | 'Website Leads'
  | 'Campaigns'
  | 'DND'
  | 'Offers'
  | 'Offer Approvals'
  | 'Inbox'
  | 'Prospect Finder'
  | 'Activity Logs'
  | 'Settings'
  | 'Settings: Agency Setup'
  | 'Settings: User Management'
  | 'Settings: Connected Mailboxes'
  | 'Settings: Background Services';
type OverviewRangePreset = '7' | '30' | '90' | 'custom';
type OverviewRange =
  | { preset: Exclude<OverviewRangePreset, 'custom'> }
  | { preset: 'custom'; from: string; to: string };
type OverviewActivityBucket = 'day' | 'week' | 'month';
type OffersTab = 'library' | 'pending-approvals';
type SettingsTab =
  | 'account' | 'companies' | 'users' | 'mailboxes'
  | 'background-services';
type AgencyTheme = 'emerald' | 'ocean' | 'royal' | 'violet' | 'rose' | 'sunset' | 'amber' | 'slate' | 'teal' | 'crimson';

const workspacePages: Page[] = [
  'overview', 'live-feed', 'prospects', 'website-leads', 'campaigns', 'dnd-emails', 'offers',
  'inbox-placement', 'scraper', 'activity-logs', 'settings',
];

interface LeadFeedRow {
  id: number;
  displayId: string;
  name: string;
  type: string;
  phone: string;
  email: string;
  address: string;
  zipcode: string;
  status: string;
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
  website: string;
  updatedAt: string;
  customFields: Record<string, string>;
}

interface TableTooltip {
  text: string;
  x: number;
  y: number;
}

interface WorkspaceUser {
  id: string;
  username: string;
  name: string;
  email: string;
  role: UserRole;
  status: UserAccountStatus;
  dailyProspectLimit: number | null;
  modules: UserModule[];
}

interface TemporaryCredentials {
  username: string;
  password: string;
  reason: 'created' | 'reset';
}

interface LiveFeedDateFilters {
  openedFrom: string;
  openedTo: string;
  createdFrom: string;
  createdTo: string;
}

interface LeadChatUiMessage {
  role: LeadChatRole;
  text: string;
  clientMessageId?: string;
  job?: LeadChatProgressSnapshot;
  prospectNames?: string[];
}

interface LeadChatProgressSnapshot {
  jobId: string;
  status: string;
  targetLeads: number;
  verifiedLeads: number;
  reservedLeads: number;
  deliveredLeads: number;
  serperRequests: number;
  currentZip: string | null;
  totalZips: number;
  exhaustedZips: number;
  failureSummary: string | null;
  createdAt?: string;
  startedAt?: string | null;
  updatedAt?: string;
  completedAt?: string | null;
}

@Component({
  selector: 'app-root',
  imports: [
    CommonModule,
    FormsModule,
    DatePickerModule,
    SelectModule,
    CdkTrapFocus,
    OverviewTab,
    LiveFeedTab,
    DndEmailsTab,
    OffersTabComponent,
    ProspectsTab,
    CampaignsTab,
    WebsiteLeadsTab,
    ScraperTabComponent,
    ActivityLogsTab,
    SettingsTabComponent,
    InboxTab,
    EcButtonDirective,
  ],
  templateUrl: './app.html',
  styleUrl: './app.scss',
  encapsulation: ViewEncapsulation.None,
})
export class App {
  protected readonly self = this;
  protected readonly auth = inject(AuthService);
  private readonly prospectsApi = inject(ProspectsService);
  private readonly dndEmailsApi = inject(DndEmailsService);
  private readonly offersApi = inject(OffersService);
  private readonly liveFeedApi = inject(LiveFeedService);
  private readonly activityLogsApi = inject(ActivityLogsService);
  private readonly workspaceUsersApi = inject(WorkspaceUsersService);
  protected readonly tenantContext = inject(TenantContextService);
  protected readonly websiteLeads = inject(WebsiteLeadsService);
  private readonly campaignsApi = inject(CampaignsService);
  private readonly notificationsApi = inject(NotificationsService);
  private readonly backgroundServicesApi = inject(BackgroundServicesService);
  private readonly mailboxesApi = inject(ConnectedMailboxesService);
  protected readonly leadPulse = inject(LeadPulseService);
  private readonly leadChatApi = inject(LeadChatService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly ngZone = inject(NgZone);
  private inboxPollTimer?: number;
  private campaignSummaryPollTimer?: number;
  private permissionRefreshTimer?: number;
  private permissionRefreshInFlight = false;
  private inboxPollInFlight = false;
  private inboxMessageRequestId = 0;
  private lastPolledMailboxId = '';
  private knownInboxMessageIds = new Set<string>();
  protected readonly loginIdentifier = signal('');
  protected readonly loginPassword = signal('');
  protected readonly loginPasswordVisible = signal(false);
  protected readonly loginRememberMe = signal(false);
  protected readonly loginError = signal('');
  protected readonly workspaceStartupError = signal('');
  protected readonly workspaceStartupLoading = signal(false);
  protected readonly selectedOwnerUserId = signal('');
  protected readonly loginLoading = signal(false);
  protected readonly idlePassword = signal('');
  protected readonly idlePasswordVisible = signal(false);
  protected readonly idleUnlockError = signal('');
  protected readonly idleUnlockLoading = signal(false);
  private idleTimer?: number;
  private readonly idleTimeoutMs = 60 * 60 * 1000;
  private readonly recordSessionActivity = () => {
    if (this.auth.user() && !this.auth.idleLocked()) this.scheduleIdleLock();
  };
  protected readonly newPassword = signal('');
  protected readonly confirmNewPassword = signal('');
  protected readonly showNewPassword = signal(false);
  protected readonly showConfirmNewPassword = signal(false);
  protected readonly passwordChangeLoading = signal(false);
  protected readonly passwordChangeError = signal('');
  protected readonly activePage = signal<Page>('overview');
  private readonly overviewRange = signal<OverviewRange>({ preset: '30' });
  protected readonly overviewRangeSelection = signal<OverviewRangePreset>('30');
  protected readonly overviewCustomRangeActive = computed(() => this.overviewRange().preset === 'custom');
  protected readonly overviewRangeEditorOpen = signal(false);
  protected readonly overviewCustomFrom = signal('');
  protected readonly overviewCustomTo = signal('');
  protected readonly overviewCalendarDefaultDate = new Date();
  protected readonly overviewCustomFromDate = computed(() =>
    this.parseOverviewDateKey(this.overviewCustomFrom()),
  );
  protected readonly overviewCustomToDate = computed(() =>
    this.parseOverviewDateKey(this.overviewCustomTo()),
  );
  protected readonly overviewDefaultFromDate = computed(() => this.overviewDateBounds().from);
  protected readonly overviewDefaultToDate = computed(() => this.overviewDateBounds().to);
  protected readonly overviewCustomRangeApplied = computed(() => {
    const range = this.overviewRange();
    return range.preset === 'custom'
      && (this.overviewCustomFrom() || range.from) === range.from
      && (this.overviewCustomTo() || range.to) === range.to;
  });
  protected readonly overviewCustomRangeError = signal('');
  protected readonly overviewProspects = signal<OverviewProspect[]>([]);
  private readonly overviewActivityRows = signal<OverviewActivity[]>([]);
  protected readonly overviewTotal = signal(0);
  protected readonly overviewQueued = signal(0);
  protected readonly overviewSent = signal(0);
  protected readonly overviewOpened = signal(0);
  private readonly overviewCampaignSent = signal(0);
  private readonly overviewCampaignOpened = signal(0);
  private readonly overviewCampaignReplies = signal(0);
  protected readonly overviewCampaigns = signal<CampaignSummary[]>([]);
  protected readonly overviewCampaignsLoading = signal(true);
  private overviewCampaignsLoadedAt = 0;
  private overviewCampaignsInFlight?: Promise<void>;
  protected readonly overviewCampaignSummary = computed(() => {
    const campaigns = this.overviewCampaigns();
    const active = campaigns.filter((campaign) => ['scheduled', 'running', 'paused'].includes(campaign.status));
    const sentCount = this.overviewCampaignSent();
    const openCount = this.overviewCampaignOpened();
    const nextSendAt = campaigns
      .filter((campaign) => campaign.status === 'running' || campaign.status === 'scheduled')
      .map((campaign) => campaign.nextSendAt)
      .filter((value): value is string => !!value)
      .sort((left, right) => Date.parse(left) - Date.parse(right))[0] ?? null;
    return {
      activeCount: active.length,
      sentCount,
      openCount,
      openRate: sentCount ? Math.min(100, Math.round((openCount / sentCount) * 100)) : 0,
      replyCount: this.overviewCampaignReplies(),
      nextSendAt,
    };
  });
  // Keep the first Overview render covered while workspace data starts loading
  // after session restoration. Subsequent loads set this signal synchronously
  // on page entry as well.
  protected readonly overviewLoading = signal(true);
  private readonly overviewLoaded = signal(false);
  protected readonly overviewError = signal('');
  protected readonly overviewMapPoints = signal<ProspectMapPoint[]>([]);
  protected readonly overviewMapOmitted = signal(0);
  private readonly overviewCategoryRows = signal<OverviewRanking[]>([]);
  private readonly overviewCityRows = signal<OverviewRanking[]>([]);

  protected readonly overviewRangeSummary = computed(() => {
    const range = this.overviewRange();
    if (range.preset !== 'custom') return `Last ${range.preset} days`;
    return `${this.formatOverviewDate(range.from)} – ${this.formatOverviewDate(range.to)}`;
  });

  protected readonly overviewActivity = computed(() => {
    const bounds = this.overviewDateBounds();
    const bucket = this.overviewActivityBucket(bounds.days);
    const points = this.createOverviewActivityPoints(bounds.from, bounds.to, bucket);

    const pointMap = new Map(points.map((point) => [point.key, point]));

    for (const row of this.overviewActivityRows()) {
      if (row.date < bounds.fromKey || row.date > bounds.toKey) continue;
      const date = this.parseOverviewDateKey(row.date);
      if (!date) continue;

      const point = pointMap.get(this.overviewActivityKey(date, bucket));
      if (!point) continue;
      point.prospects += row.prospects;
      point.sent += row.sent;
      point.opened += row.opened;
    }

    return points;
  });

  protected readonly overviewActivityLabelStep = computed(() =>
    Math.max(1, Math.ceil(this.overviewActivity().length / 10)),
  );

  protected readonly overviewActivityMax = computed(() => {
    const max = Math.max(
      1,
      ...this.overviewActivity().flatMap((point) => [point.prospects, point.sent, point.opened]),
    );
    const roughStep = max / 4;
    const magnitude = 10 ** Math.floor(Math.log10(roughStep));
    const normalized = roughStep / magnitude;
    const step = (normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10) * magnitude;
    return Math.max(4, step * 4);
  });

  protected overviewCampaignNextSend(): string {
    const value = this.overviewCampaignSummary().nextSendAt;
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime())
      ? '—'
      : date.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  }

  protected readonly overviewActivityPaths = computed(() => ({
    prospects: this.overviewChartPath('prospects'),
    sent: this.overviewChartPath('sent'),
    opened: this.overviewChartPath('opened'),
  }));

  private overviewChartPath(series: 'prospects' | 'sent' | 'opened'): string {
    const points = this.overviewActivity();
    const max = this.overviewActivityMax();

    if (!points.length) return '';

    const coordinates = points.map((point, index) => ({
      x: points.length === 1 ? 0 : index / (points.length - 1) * 100,
      y: 100 - point[series] / max * 94,
    }));
    return coordinates.slice(1).reduce(
      (path, point, index) => {
        const previous = coordinates[index];
        const midpoint = { x: (previous.x + point.x) / 2, y: (previous.y + point.y) / 2 };
        return `${path} Q ${previous.x} ${previous.y} ${midpoint.x} ${midpoint.y}`;
      },
      `M ${coordinates[0].x} ${coordinates[0].y}`,
    ) + ` T ${coordinates.at(-1)!.x} ${coordinates.at(-1)!.y}`;
  }

  private overviewLoadSequence = 0;
  private readonly overviewCache = new Map<
    string,
    { data: ProspectOverviewResponse; loadedAt: number }
  >();
  private readonly overviewInFlight = new Map<string, Promise<void>>();
  private readonly overviewCacheTtlMs = 30_000;
  protected readonly sidebarCollapsed = signal(false);
  protected readonly mobileMenuOpen = signal(false);
  protected readonly companySwitcherOpen = signal(false);
  protected readonly darkMode = signal(false);
  protected readonly filterOpen = signal(false);
  protected readonly liveOpenedFrom = signal('');
  protected readonly liveOpenedTo = signal('');
  protected readonly liveCreatedFrom = signal('');
  protected readonly liveCreatedTo = signal('');
  private readonly appliedLiveDateFilters = signal<LiveFeedDateFilters>({
    openedFrom: '',
    openedTo: '',
    createdFrom: '',
    createdTo: '',
  });
  protected readonly liveSearchField = signal<LiveFeedSearchField>('name');
  protected readonly liveSearchFields = [
    { label: 'ID', value: 'id' },
    { label: 'Name', value: 'name' },
    { label: 'Type', value: 'type' },
    { label: 'Zipcode', value: 'zipcode' },
    { label: 'Status', value: 'status' },
  ] satisfies ReadonlyArray<{ label: string; value: LiveFeedSearchField }>;
  protected readonly liveSearchTerm = signal('');
  private liveSearchTimer: ReturnType<typeof setTimeout> | undefined;
  protected readonly prospectSearchField = signal<LeadSearchField>('all');
  protected readonly prospectSearchFields = [
    { label: 'ID', value: 'id' },
    { label: 'Name', value: 'name' },
    { label: 'Type', value: 'type' },
    { label: 'Zipcode', value: 'zipcode' },
    { label: 'Status', value: 'status' },
    { label: 'Email', value: 'email' },
  ] satisfies ReadonlyArray<{ label: string; value: LeadSearchField }>;
  protected readonly prospectSearchTerm = signal('');
  protected readonly prospectSearchOpen = signal(false);
  protected readonly prospectCommandSearchTerm = signal('');
  protected readonly prospectCommandSearchRows = signal<ProspectRow[]>([]);
  protected readonly prospectCommandSearchCount = signal(0);
  protected readonly prospectCommandSearchLoading = signal(false);
  protected readonly prospectCommandSearchError = signal('');
  private prospectCommandSearchTimer: ReturnType<typeof setTimeout> | undefined;
  private prospectCommandSearchSequence = 0;
  protected readonly selectedProspectHighlightId = signal<number | null>(null);
  private selectedProspectHighlightTimer: ReturnType<typeof setTimeout> | undefined;
  private prospectSearchTimer: ReturnType<typeof setTimeout> | undefined;
  protected readonly currentPage = signal(1);
  protected readonly prospectCurrentPage = signal(1);
  protected readonly pageSize = 21;
  protected readonly prospectPageSize = signal(20);
  protected readonly prospectPageSizeOptions = [20, 50, 100] as const;
  protected readonly activityLogPageSize = 25;
  protected readonly toast = signal('');
  protected readonly toastKind = signal<'success' | 'error'>('success');
  protected readonly emailNotifications = signal(true);
  protected readonly liveNotifications = signal(true);
  protected readonly notificationPanelOpen = signal(false);
  protected readonly notifications = signal<AppNotification[]>([]);
  protected readonly notificationUnreadCount = signal(0);
  protected readonly selectedLead = signal<LeadFeedRow | ProspectRow | null>(null);
  protected readonly emailEditMode = signal(false);
  protected readonly emailDraftRecipient = signal('');
  protected readonly emailDraftSubject = signal('');
  protected readonly emailDraftBody = signal('');
  protected readonly tableTooltip = signal<TableTooltip | null>(null);
  protected readonly scraperTab = signal<ScraperTab>('single');
  protected readonly scraperBusinessType = signal('All Types');
  protected readonly scraperFileName = signal('');
  protected readonly bulkScrapeLoading = signal(false);
  protected readonly bulkScrapeTotal = signal(0);
  protected readonly scraperSchedule = signal('Daily at 6:00 AM');
  protected readonly scraperScheduledEnabled = signal(true);
  protected readonly scraperLeadCount = signal(0);
  private readonly scraperFile = signal<File | null>(null);
  protected readonly leadChatMessages = signal<LeadChatUiMessage[]>([]);
  protected readonly leadChatInput = signal('');
  protected readonly leadChatConversationId = signal<string | null>(null);
  protected readonly leadChatLoading = signal(false);
  protected readonly leadChatState = signal<LeadChatState>('fresh');
  protected readonly leadChatError = signal('');
  protected readonly leadChatStructuredRequest = signal<StructuredLeadRequest | null>(null);
  protected readonly leadChatMissingFields = signal<string[]>([]);
  protected readonly leadChatJobId = signal<string | null>(null);
  protected readonly leadChatFailedMessage = signal<LeadChatMessageRequest | null>(null);
  protected readonly leadChatCanRetry = signal(false);
  protected readonly leadChatJob = signal<LeadChatProgressSnapshot | null>(null);
  protected readonly dailyEmailUsage = signal<DailyEmailUsage | null>(null);
  protected readonly dailyEmailUsageLoading = signal(false);
  protected readonly dailyEmailUsageError = signal(false);
  protected readonly leadChatQuota = signal<LeadChatQuotaResponse | null>(null);
  protected readonly leadChatQuotaLoading = signal(false);
  protected readonly leadChatQuotaError = signal(false);
  protected readonly leadChatRecoveryLoading = signal(false);
  protected readonly leadChatRecoveryError = signal('');
  protected readonly leadChatCancelConfirmationOpen = signal(false);
  protected readonly leadChatNewSearchConfirmationOpen = signal(false);
  protected readonly leadChatCancelling = signal(false);
  protected readonly leadChatCancelError = signal('');
  protected readonly leadChatRecentConversations = signal<LeadChatConversationSummaryResponse[]>(
    [],
  );
  protected readonly leadChatRecentsLoading = signal(false);
  protected readonly leadChatRecentsError = signal('');
  protected readonly leadChatRecentsCollapsed = signal(false);
  protected readonly leadSearchProspects = signal<ApiProspect[]>([]);
  protected readonly leadSearchActivityOverride = signal('');
  private readonly leadChatConversationStorageKey = 'ecusa-lead-chat-conversation-id';
  private readonly leadChatJobStorageKey = 'ecusa-lead-chat-job-id';
  private readonly activePageStorageKey = 'ecusa-active-page';
  private readonly leadChatJobPollIntervalMs = 5000;
  private leadChatJobPollTimer: ReturnType<typeof setTimeout> | null = null;
  private leadChatJobPollInFlight = false;
  private leadChatRecoveryQueued = false;
  private readonly pendingLeadSearchProspects = new Map<number, LeadPulseEvent<ApiProspect>>();
  private leadSearchActivityTimer: ReturnType<typeof setTimeout> | null = null;
  protected readonly leadChatExamples = [
    'Find 20 plumbers in Columbus, Ohio',
    'Find 15 restaurants in 43215',
    'Find 30 local HVAC companies around Columbus and exclude large chains',
  ];
  protected readonly currentUserRole = signal<UserRole>('Super Admin');
  protected readonly settingsTab = signal<SettingsTab>('account');
  protected readonly agencyName = signal('');
  protected readonly agencyLogoDataUrl = signal<string | null>(null);
  protected readonly agencyTheme = signal<AgencyTheme>('emerald');
  protected readonly agencyThemeOptions: { label: string; value: AgencyTheme; colors: string[] }[] = [
    { label: 'Emerald', value: 'emerald', colors: ['#092c1f', '#168b46', '#9ac43c'] },
    { label: 'Ocean', value: 'ocean', colors: ['#083344', '#0891b2', '#22d3ee'] },
    { label: 'Royal Blue', value: 'royal', colors: ['#172554', '#2563eb', '#60a5fa'] },
    { label: 'Violet', value: 'violet', colors: ['#2e1065', '#7c3aed', '#a78bfa'] },
    { label: 'Rose', value: 'rose', colors: ['#4c0519', '#e11d48', '#fb7185'] },
    { label: 'Sunset', value: 'sunset', colors: ['#431407', '#ea580c', '#fb923c'] },
    { label: 'Amber', value: 'amber', colors: ['#422006', '#d97706', '#f59e0b'] },
    { label: 'Slate', value: 'slate', colors: ['#1e293b', '#475569', '#94a3b8'] },
    { label: 'Teal', value: 'teal', colors: ['#042f2e', '#0d9488', '#2dd4bf'] },
    { label: 'Crimson', value: 'crimson', colors: ['#450a0a', '#dc2626', '#f87171'] },
  ];
  protected readonly agencySettingsSaving = signal(false);
  protected readonly agencySettingsError = signal('');
  protected readonly companyAdminLoading = signal(false);
  protected readonly companyAdminError = signal('');
  protected readonly newCompanyName = signal('');
  protected readonly newCompanySlug = signal('');
  protected readonly canManageUsers = computed(
    () =>
      this.tenantContext.current()?.isSuperAdmin ||
      this.hasModule('Settings: User Management') ||
      false,
  );
  protected readonly canViewDndEmails = computed(
    () =>
      this.currentUserRole() === 'Super Admin' ||
      (
        (this.auth.user()?.modules?.includes('dnd') ?? false) &&
        (this.tenantContext.current()?.permissions.includes('suppression.read') ?? false)
      ),
  );
  protected readonly scraperServiceName = signal('Scraper Service');
  protected readonly sendEmailServiceName = signal('Send Email Service');
  protected readonly scraperWebhookDraft = signal('');
  protected readonly sendEmailWebhookDraft = signal('');
  protected readonly scraperWebhookUpdatedAt = signal('');
  protected readonly sendEmailWebhookUpdatedAt = signal('');
  protected readonly backgroundServicesLoading = signal(false);
  protected readonly backgroundServicesSaving = signal(false);
  protected readonly backgroundServicesError = signal('');
  protected readonly mailboxes = signal<ConnectedMailbox[]>([]);
  protected readonly mailboxesLoading = signal(false);
  protected readonly mailboxError = signal('');
  protected readonly inboxMessages = signal<MailboxMessageSummary[]>([]);
  protected readonly unreadInboxCount = computed(
    () => this.inboxMessages().filter((message) => !message.isRead).length,
  );
  protected readonly selectedInboxMailboxId = signal('');
  protected readonly selectedInboxMessage = signal<MailboxMessage | null>(null);
  protected readonly inboxMessageLoading = signal(false);
  protected readonly inboxLoading = signal(false);
  protected readonly inboxError = signal('');
  protected readonly composeOpen = signal(false);
  protected readonly composeTo = signal('');
  protected readonly composeSubject = signal('');
  protected readonly composeBody = signal('');
  protected readonly composeReplyToId = signal<number | null>(null);
  protected readonly composeMailboxId = signal('');
  protected readonly composeSending = signal(false);
  protected readonly scraperDiscoveryProvider = signal('google_only');
  protected readonly scraperGoogleKey = signal('');
  protected readonly scraperGoogleKeyConfigured = signal(false);
  protected readonly scraperGoogleKeyTesting = signal(false);
  protected readonly scraperGoogleKeyTestResult = signal<{
    valid: boolean;
    message: string;
  } | null>(null);
  protected readonly scraperGoogleUrl = signal('https://places.googleapis.com/v1');
  protected readonly scraperSerperKey = signal('');
  protected readonly scraperSerperUrl = signal('https://google.serper.dev');
  protected readonly scraperIntentProvider = signal('groq');
  protected readonly scraperPrimaryModel = signal('openai/gpt-oss-20b');
  protected readonly scraperPrimaryUrl = signal('https://api.groq.com/openai/v1');
  protected readonly scraperPrimaryKey = signal('');
  protected readonly scraperFallbackProvider = signal('gemini');
  protected readonly scraperDiscoveryProviders = [
    { label: 'Google Places', value: 'google_only' },
    { label: 'Serper', value: 'serper_only' },
    { label: 'Serper + Google', value: 'serper_google' },
  ];
  protected readonly scraperAiProviders = [
    { label: 'Groq', value: 'groq' },
    { label: 'Gemini', value: 'gemini' },
    { label: 'Ollama', value: 'ollama' },
    { label: 'Auto', value: 'auto' },
  ];
  protected readonly scraperFallbackProviders = [
    { label: 'Gemini', value: 'gemini' },
    { label: 'Groq', value: 'groq' },
    { label: 'Ollama', value: 'ollama' },
    { label: 'None', value: '' },
  ];
  protected readonly scraperFallbackModel = signal('gemini-2.5-flash-lite');
  protected readonly scraperFallbackUrl = signal(
    'https://generativelanguage.googleapis.com/v1beta',
  );
  protected readonly scraperFallbackKey = signal('');
  protected readonly scraperAiModels: Record<string, string[]> = {
    groq: [
      'openai/gpt-oss-20b',
      'openai/gpt-oss-120b',
      'llama-3.3-70b-versatile',
      'llama-3.1-8b-instant',
    ],
    gemini: ['gemini-2.5-flash-lite', 'gemini-2.5-flash', 'gemini-2.5-pro', 'gemini-2.0-flash'],
    ollama: ['gpt-oss:20b-cloud', 'gpt-oss:120b-cloud', 'llama3.2', 'qwen3'],
    auto: ['openai/gpt-oss-20b'],
  };
  protected readonly selectedManagedUser = signal<WorkspaceUser | null>(null);
  protected readonly userEditorRole = signal<UserRole>('User');
  protected readonly userEditorStatus = signal<UserAccountStatus>('Active');
  protected readonly userEditorDailyProspectLimit = signal<number | null>(null);
  protected readonly userEditorModules = signal<UserModule[]>([]);
  protected readonly workspaceUsers = signal<WorkspaceUser[]>([]);
  protected readonly dataOwnerOptions = computed(() => [
    { id: '', name: 'All company users' },
    ...this.workspaceUsers().map(({ id, name }) => ({ id, name })),
  ]);
  protected readonly workspaceUsersLoading = signal(false);
  protected readonly workspaceUsersError = signal('');
  protected readonly addUserOpen = signal(false);
  protected readonly addUserFullName = signal('');
  protected readonly addUserUsername = signal('');
  protected readonly addUserEmail = signal('');
  protected readonly addUserRole = signal<UserRole>('User');
  protected readonly addUserStatus = signal<UserAccountStatus>('Active');
  protected readonly addUserDailyProspectLimit = signal<number | null>(null);
  protected readonly addUserModules = signal<UserModule[]>(['Prospects', 'DND']);
  protected readonly offers = signal<Offer[]>([]);
  protected readonly dndEmails = signal<DndEmail[]>([]);
  protected readonly dndEmailsLoading = signal(false);
  protected readonly dndEmailsError = signal('');
  protected readonly offersTab = signal<OffersTab>('library');
  protected readonly pendingOffers = signal<Offer[]>([]);
  protected readonly pendingOffersLoading = signal(false);
  protected readonly pendingOffersError = signal('');
  protected readonly reviewOffer = signal<Offer | null>(null);
  protected readonly reviewDecision = signal<'approve' | 'reject'>('approve');
  protected readonly reviewReason = signal('');
  protected readonly reviewSaving = signal(false);
  protected readonly offersLoading = signal(false);
  protected readonly offersError = signal('');
  protected readonly offerComposerOpen = signal(false);
  protected readonly editingOfferId = signal<number | null>(null);
  protected readonly offerMenuId = signal<number | null>(null);
  protected readonly offerName = signal('');
  protected readonly offerSubject = signal('');
  protected readonly offerBody = signal('');
  protected readonly selectedOfferIsActive = computed(() =>
    this.offers().some((offer) => offer.id === this.editingOfferId() && offer.isActive),
  );
  protected readonly prospectNameToken = '{{name}}';
  protected readonly offerSaving = signal(false);
  protected readonly togglingOfferId = signal<number | null>(null);
  protected readonly deletingOfferId = signal<number | null>(null);
  protected readonly deleteOfferCandidate = signal<Offer | null>(null);
  protected readonly addUserSaving = signal(false);
  protected readonly addUserError = signal('');
  protected readonly userEditorSaving = signal(false);
  protected readonly userEditorError = signal('');
  protected readonly resettingUserId = signal<string | null>(null);
  protected readonly temporaryCredentials = signal<TemporaryCredentials | null>(null);
  protected readonly availableUserRoles: UserRole[] = [
    'Admin',
    'User',
  ];
  protected readonly availableUserStatuses: UserAccountStatus[] = ['Active', 'Suspended'];
  protected readonly availableUserModules: UserModule[] = [
    'Overview',
    'Prospects',
    'Campaigns',
    'DND',
    'Inbox',
    'Prospect Finder',
    'Activity Logs',
    'Settings',
    'Settings: Agency Setup',
    'Settings: User Management',
    'Settings: Connected Mailboxes',
    'Settings: Background Services',
  ];
  protected readonly availableSettingsModules: UserModule[] = [];
  private readonly prospectEmailOverrides = signal<Record<number, EmailDraft>>({});

  protected readonly leadChatHasConversation = computed(() => this.leadChatMessages().length > 0);
  protected readonly leadChatComposerLocked = computed(
    () =>
      this.leadChatLoading() ||
      this.leadChatRecoveryLoading() ||
      ['job_created', 'failed', 'cancelled', 'expired'].includes(this.leadChatState()),
  );
  protected readonly leadChatJobCancellable = computed(() => {
    const status = this.leadChatJob()?.status;
    return (
      !this.leadChatCancelling() &&
      (status === 'pending' ||
        status === 'running' ||
        (!status && this.leadChatState() === 'job_created'))
    );
  });
  protected readonly leadSearchProgress = computed(() => {
    const job = this.leadChatJob();
    if (!job?.targetLeads) return 0;
    return Math.min(100, Math.round((this.leadSearchDisplayedCount() / job.targetLeads) * 100));
  });
  protected readonly leadSearchDisplayedCount = computed(() => {
    const job = this.leadChatJob();
    return job?.deliveredLeads ?? 0;
  });
  protected readonly dailyEmailUsageProgress = computed(() => {
    const usage = this.dailyEmailUsage();
    if (!usage?.dailyLimit) return 0;
    return Math.min(100, Math.round((usage.usedToday / usage.dailyLimit) * 100));
  });
  protected readonly dailyEmailRemaining = computed(() => {
    const usage = this.dailyEmailUsage();
    return usage ? Math.max(0, usage.dailyLimit - usage.usedToday) : 0;
  });
  protected readonly dailyEmailUsageExhausted = computed(() =>
    this.dailyEmailUsage() !== null && this.dailyEmailRemaining() === 0,
  );
  protected readonly leadChatQuotaProgress = computed(() => {
    const quota = this.leadChatQuota();
    if (!quota?.dailyLimit) return 0;
    return Math.min(100, Math.round(((quota.usedToday + quota.reserved) / quota.dailyLimit) * 100));
  });
  protected readonly leadChatQuotaExhausted = computed(() => this.leadChatQuota()?.remaining === 0);
  protected readonly overviewOpenRate = computed(() => {
    const contacted = this.overviewSent() + this.overviewOpened();
    return contacted ? Math.round((this.overviewOpened() / contacted) * 100) : 0;
  });
  protected readonly overviewDeliveredRate = computed(() => {
    const job = this.leadChatJob();
    return job?.targetLeads
      ? Math.min(100, Math.round((job.deliveredLeads / job.targetLeads) * 100))
      : 0;
  });
  protected readonly overviewRecentProspects = computed(() =>
    [...this.overviewProspects()]
      .sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt))
      .slice(0, 8),
  );
  protected readonly overviewCategories = computed(() =>
    this.toOverviewRankingRows(this.overviewCategoryRows()),
  );
  protected readonly overviewCities = computed(() =>
    this.toOverviewRankingRows(this.overviewCityRows()),
  );
  protected readonly leadSearchCurrentActivity = computed(() => {
    if (this.leadChatCancelling()) return 'Stopping the search safely';
    const job = this.leadChatJob();
    if (!job) return 'Preparing your search';
    if (this.leadSearchActivityOverride()) return this.leadSearchActivityOverride();
    if (job.status === 'completed') return 'All requested prospects were delivered';
    if (job.status === 'partially_completed')
      return `${job.deliveredLeads} prospects delivered; no more qualifying matches were found`;
    if (job.status === 'cancelled') return 'Search stopped — delivered prospects were preserved';
    if (job.status === 'failed')
      return job.failureSummary || 'The search encountered a system error';
    if (job.reservedLeads > job.deliveredLeads) return 'Adding a qualified prospect';
    if (job.verifiedLeads > job.deliveredLeads) return 'Checking verified contacts for duplicates';
    if (job.currentZip) return `Searching for qualified businesses in ${job.currentZip}`;
    return 'Discovering businesses';
  });
  protected readonly liveFeedRows = signal<LeadFeedRow[]>([]);
  protected readonly liveFeedTotalCount = signal(0);
  protected readonly liveFeedLoading = signal(false);
  protected readonly liveFeedError = signal('');
  protected readonly prospectRows = signal<ProspectRow[]>([]);
  protected readonly prospectSortColumn = signal('prospect');
  protected readonly prospectSortDirection = signal<'asc' | 'desc'>('asc');
  protected readonly prospectCustomFieldColumns = signal<string[]>([]);
  protected readonly isSaasSuperAdmin = computed(() => !!this.tenantContext.current()?.isSuperAdmin);
  protected readonly prospectColumns = [
    { id: 'prospect', label: 'Prospect' }, { id: 'type', label: 'Type' },
    { id: 'email', label: 'Email' }, { id: 'phone', label: 'Phone #' },
    { id: 'website', label: 'Website' }, { id: 'location', label: 'Location' },
    { id: 'status', label: 'Status' },
  ] as const;
  protected readonly allProspectColumns = computed(() => [
    ...this.prospectColumns,
    ...this.prospectCustomFieldColumns().map((label: string) => ({ id: `custom:${label}`, label })),
  ]);
  protected readonly prospectColumnMenuOpen = signal(false);
  protected readonly selectedProspectColumns = signal<Set<string>>(this.loadProspectColumns());
  private readonly knownProspectColumns = signal<Set<string>>(this.loadKnownProspectColumns());

  protected prospectColumnVisible(column: string): boolean {
    return !this.isSaasSuperAdmin()
      || this.selectedProspectColumns().has(column)
      || column.startsWith('custom:') && !this.knownProspectColumns().has(column);
  }

  protected toggleProspectColumnMenu(): void {
    this.prospectColumnMenuOpen.update((value) => !value);
  }

  protected toggleProspectColumn(column: string): void {
    if (!this.isSaasSuperAdmin()) return;
    this.selectedProspectColumns.update((current) => {
      const next = new Set(current);
      const known = new Set(this.knownProspectColumns());
      const currentlyVisible = this.prospectColumnVisible(column);
      if (currentlyVisible) {
        if (this.prospectVisibleColumnCount() > 2) next.delete(column);
      } else {
        next.add(column);
      }
      known.add(column);
      localStorage.setItem('pulse.prospects.visible-columns', JSON.stringify([...next]));
      localStorage.setItem('pulse.prospects.known-columns', JSON.stringify([...known]));
      this.knownProspectColumns.set(known);
      return next;
    });
  }

  protected prospectVisibleColumnCount(): number {
    return this.allProspectColumns().filter((column: { id: string }) => this.prospectColumnVisible(column.id)).length + 1;
  }

  private loadProspectColumns(): Set<string> {
    const all: string[] = this.prospectColumns.map((column) => column.id);
    try {
      const saved: unknown = JSON.parse(localStorage.getItem('pulse.prospects.visible-columns') ?? '[]');
      const valid = Array.isArray(saved) ? saved.filter((column): column is string => typeof column === 'string' && all.includes(column)) : [];
      return new Set(valid.length ? valid : all);
    } catch { return new Set(all); }
  }

  private loadKnownProspectColumns(): Set<string> {
    const standard = this.prospectColumns.map((column) => column.id);
    try {
      const saved: unknown = JSON.parse(localStorage.getItem('pulse.prospects.known-columns') ?? '[]');
      return new Set(Array.isArray(saved) ? [...standard, ...saved.filter((column): column is string => typeof column === 'string')] : standard);
    } catch { return new Set(standard); }
  }
  protected readonly prospectTotalCount = signal(0);
  protected readonly prospectAvailableTotalCount = signal(0);
  protected readonly prospectFollowUpNeededCount = signal(0);
  protected readonly prospectNoResponseCount = signal(0);
  protected readonly prospectEngagedOpenedCount = signal(0);
  protected readonly prospectRepliesToHandleCount = signal(0);
  protected readonly activeProspectKpi = signal<'queued' | 'sent' | 'opened' | 'replied' | null>(null);
  private readonly unreadProspectIds = signal<ReadonlySet<number>>(new Set());
  protected readonly unreadProspectCount = computed(() => this.unreadProspectIds().size);
  protected readonly prospectsLoading = signal(true);
  protected readonly prospectsExporting = signal(false);
  protected readonly prospectsError = signal('');
  protected readonly activityLogRows = signal<ActivityLogRecord[]>([]);
  protected readonly activityLogTotalCount = signal(0);
  protected readonly activityLogCurrentPage = signal(1);
  protected readonly activityLogSource = signal('All');
  protected readonly activityLogEventType = signal('All');
  protected readonly activityLogSources = [
    { label: 'All sources', value: 'All' },
    { label: 'Prospects', value: 'Prospects' },
    { label: 'Live Feed', value: 'Live Feed' },
    { label: 'Scraper', value: 'Scraper' },
  ];
  protected readonly activityLogEventTypes = [
    { label: 'All events', value: 'All' },
    { label: 'Prospect created', value: 'prospect_created' },
    { label: 'Status changed', value: 'prospect_status_changed' },
    { label: 'Live Feed created', value: 'live_feed_created' },
    { label: 'Live Feed updated', value: 'live_feed_updated' },
    { label: 'Scraper started', value: 'scraper_run_started' },
    { label: 'Scraper completed', value: 'scraper_run_completed' },
    { label: 'Scraper failed', value: 'scraper_run_failed' },
  ];
  protected readonly activityLogSearch = signal('');
  protected readonly activityLogsLoading = signal(false);
  protected readonly activityLogsError = signal('');
  protected readonly sendingProspectId = signal<number | null>(null);
  private prospectLoadSequence = 0;
  private liveFeedLoadSequence = 0;
  private prospectHighlightTimer: ReturnType<typeof setTimeout> | undefined;

  protected readonly filteredActivities = computed(() => this.liveFeedRows());
  protected readonly unreadNotificationCount = computed(() => this.notificationUnreadCount());

  protected readonly totalPages = computed(() =>
    Math.max(1, Math.ceil(this.liveFeedTotalCount() / this.pageSize)),
  );

  protected readonly paginatedLeadRows = computed(() => this.liveFeedRows());

  protected readonly pageNumbers = computed(() =>
    Array.from({ length: this.totalPages() }, (_, index) => index + 1),
  );

  protected readonly activeFilterCount = computed(() => {
    const filters = this.appliedLiveDateFilters();
    return (
      Number(Boolean(filters.openedFrom || filters.openedTo)) +
      Number(Boolean(filters.createdFrom || filters.createdTo))
    );
  });

  protected readonly displayedStart = computed(() =>
    this.liveFeedRows().length ? (this.currentPage() - 1) * this.pageSize + 1 : 0,
  );

  protected readonly displayedEnd = computed(() =>
    this.liveFeedRows().length
      ? Math.min(this.displayedStart() + this.liveFeedRows().length - 1, this.liveFeedTotalCount())
      : 0,
  );

  protected readonly filteredProspectRows = computed(() => this.prospectRows());

  protected readonly prospectTotalPages = computed(() =>
    Math.max(1, Math.ceil(this.prospectTotalCount() / this.prospectPageSize())),
  );

  protected readonly paginatedProspectRows = computed(() => {
    const column = this.prospectSortColumn();
    const direction = this.prospectSortDirection() === 'asc' ? 1 : -1;
    return [...this.prospectRows()].sort((left, right) => {
      const value = (row: ProspectRow): string => column.startsWith('custom:')
        ? row.customFields[column.slice(7)] ?? ''
        : column === 'prospect' ? row.name
        : column === 'location' ? row.address
        : String((row as unknown as Record<string, unknown>)[column] ?? '');
      return value(left).localeCompare(value(right), undefined, { numeric: true, sensitivity: 'base' }) * direction;
    });
  });

  protected sortProspectsBy(column: string): void {
    if (this.prospectSortColumn() === column)
      this.prospectSortDirection.update(direction => direction === 'asc' ? 'desc' : 'asc');
    else { this.prospectSortColumn.set(column); this.prospectSortDirection.set('asc'); }
  }

  protected prospectSortMark(column: string): string {
    return this.prospectSortColumn() !== column ? '↕' : this.prospectSortDirection() === 'asc' ? '↑' : '↓';
  }

  protected readonly prospectPageNumbers = computed(() =>
    this.pageNumberWindow(this.prospectCurrentPage(), this.prospectTotalPages()),
  );

  protected readonly prospectHasPreviousPageGroup = computed(
    () => this.prospectPageNumbers()[0] > 1,
  );

  protected readonly prospectHasNextPageGroup = computed(
    () => (this.prospectPageNumbers().at(-1) ?? 1) < this.prospectTotalPages(),
  );

  protected readonly prospectDisplayedStart = computed(() =>
    this.prospectTotalCount()
      ? (this.prospectCurrentPage() - 1) * this.prospectPageSize() + 1
      : 0,
  );

  protected readonly prospectDisplayedEnd = computed(() =>
    Math.min(this.prospectCurrentPage() * this.prospectPageSize(), this.prospectTotalCount()),
  );

  protected readonly activityLogTotalPages = computed(() =>
    Math.max(1, Math.ceil(this.activityLogTotalCount() / this.activityLogPageSize)),
  );

  protected readonly activityLogPageNumbers = computed(() =>
    this.pageNumberWindow(this.activityLogCurrentPage(), this.activityLogTotalPages()),
  );

  protected readonly activityLogHasPreviousPageGroup = computed(
    () => this.activityLogPageNumbers()[0] > 1,
  );

  protected readonly activityLogHasNextPageGroup = computed(
    () => (this.activityLogPageNumbers().at(-1) ?? 1) < this.activityLogTotalPages(),
  );

  protected readonly activityLogDisplayedStart = computed(() =>
    this.activityLogRows().length
      ? (this.activityLogCurrentPage() - 1) * this.activityLogPageSize + 1
      : 0,
  );

  protected readonly activityLogDisplayedEnd = computed(() =>
    Math.min(
      this.activityLogDisplayedStart() + this.activityLogRows().length - 1,
      this.activityLogTotalCount(),
    ),
  );

  constructor() {
    const handleAccessRevoked = (event: Event) => {
      const message = (event as CustomEvent<{ message?: string }>).detail?.message;
      this.logout();
      this.loginError.set(message || 'Your company access is no longer active.');
    };
    window.addEventListener('ecusa:tenant-access-revoked', handleAccessRevoked);
    const refreshPermissions = () => {
      if (document.visibilityState === 'visible') void this.refreshActivePermissions();
    };
    window.addEventListener('focus', refreshPermissions);
    document.addEventListener('visibilitychange', refreshPermissions);
    this.permissionRefreshTimer = window.setInterval(refreshPermissions, 15_000);
    for (const event of ['pointerdown','keydown','scroll','touchstart'])
      window.addEventListener(event,this.recordSessionActivity,{passive:true});
    effect(() => {
      const locked = this.activePage() === 'scraper';
      document.documentElement.classList.toggle('scraper-viewport-locked', locked);
      document.body.classList.toggle('scraper-viewport-locked', locked);
    });
    this.destroyRef.onDestroy(() => {
      this.stopLeadChatJobPolling();
      this.stopInboxPolling();
      this.stopCampaignSummaryPolling();
      if (this.leadSearchActivityTimer) clearTimeout(this.leadSearchActivityTimer);
      if (this.prospectHighlightTimer) clearTimeout(this.prospectHighlightTimer);
      document.documentElement.classList.remove('scraper-viewport-locked');
      document.body.classList.remove('scraper-viewport-locked');
      window.removeEventListener('ecusa:tenant-access-revoked', handleAccessRevoked);
      window.removeEventListener('focus', refreshPermissions);
      document.removeEventListener('visibilitychange', refreshPermissions);
      if (this.permissionRefreshTimer) window.clearInterval(this.permissionRefreshTimer);
      for (const event of ['pointerdown','keydown','scroll','touchstart'])
        window.removeEventListener(event,this.recordSessionActivity);
      if(this.idleTimer) window.clearTimeout(this.idleTimer);
    });
    this.leadPulse.prospectCreated$
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((event) => this.handleProspectCreated(event));
    this.leadPulse.prospectUpdated$
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((event) => this.handleProspectUpdated(event));
    this.leadPulse.notificationCreated$
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((event) => this.handleNotificationCreated(event));
    this.leadPulse.liveFeedChanged$.pipe(takeUntilDestroyed(this.destroyRef)).subscribe(() => {
      if (this.hasModule('Live Feed')) void this.loadLiveFeed();
    });
    this.leadPulse.inboxChanged$.pipe(takeUntilDestroyed(this.destroyRef)).subscribe(event => {
      if (!this.hasModule('Inbox')) return;
      this.mailboxesApi.invalidateMailbox(event.mailboxId);
      void this.refreshInbox(true,false);
      const opened=this.selectedInboxMessage();
      if (opened?.mailboxId===event.mailboxId && !this.inboxMessageLoading()) void this.openInboxMessage(opened,true);
    });
    this.leadPulse.connected$.pipe(takeUntilDestroyed(this.destroyRef)).subscribe(() => {
      this.mailboxesApi.clearInboxCache();
      if(this.hasModule('Inbox')) {
        void this.refreshInbox(false,false);
        const opened=this.selectedInboxMessage();
        if(opened && !this.inboxMessageLoading()) void this.openInboxMessage(opened,true);
      }
      this.refreshRealtimeData();
      void this.resyncCurrentLeadChatJob();
    });
    this.leadPulse.jobProgress$
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((event) => this.handleLeadSearchJobProgress(event));

    const savedTheme = window.localStorage.getItem('energy-center-theme');
    const prefersDark = window.matchMedia?.('(prefers-color-scheme: dark)').matches;
    this.darkMode.set(savedTheme ? savedTheme === 'dark' : prefersDark);
    document.documentElement.classList.toggle('dark-theme', this.darkMode());

    const workspaceLocation = new URLSearchParams(window.location.search);
    const requestedPage = workspaceLocation.get('page') as Page | null;
    const savedActivePage = (
      requestedPage && workspacePages.includes(requestedPage)
        ? requestedPage
        : window.sessionStorage.getItem(this.activePageStorageKey)
    ) as Page | null;
    if (
      savedActivePage &&
      workspacePages.includes(savedActivePage)
    ) {
      this.activePage.set(
        savedActivePage === 'live-feed' || savedActivePage === 'offers'
          ? 'prospects'
          : savedActivePage,
      );
    }
    const requestedSettingsTab = workspaceLocation.get('settings') as SettingsTab | null;
    if (requestedSettingsTab && ['account', 'companies', 'users', 'mailboxes', 'background-services'].includes(requestedSettingsTab))
      this.settingsTab.set(requestedSettingsTab);
    const requestedScraperTab = workspaceLocation.get('finder') as ScraperTab | null;
    if (requestedScraperTab && ['single', 'bulk', 'scheduled'].includes(requestedScraperTab))
      this.scraperTab.set(requestedScraperTab);
    const requestedOffersTab = workspaceLocation.get('offers') as OffersTab | null;
    if (requestedOffersTab && ['library', 'pending-approvals'].includes(requestedOffersTab))
      this.offersTab.set(requestedOffersTab);
    const hasSavedLeadSearch =
      window.sessionStorage.getItem(this.leadChatConversationStorageKey) ||
      window.sessionStorage.getItem(this.leadChatJobStorageKey);
    if (hasSavedLeadSearch) {
      this.leadChatRecoveryQueued = true;
      this.leadChatRecoveryLoading.set(true);
    }

    void this.auth.restoreSession().then(async () => {
      this.applyAuthenticatedRole(this.auth.user());
      const user = this.auth.user();
      if (!user) {
        if (this.leadChatRecoveryQueued) this.newLeadSearch();
        return;
      }
      if (!user.mustChangePassword) {
        this.scheduleIdleLock();
        if (!this.tenantContext.current()) await this.initializeTenantContext();
        if (this.leadChatRecoveryQueued && !this.hasModule('Prospect Finder')) {
          this.newLeadSearch();
        }
        const recovery = this.leadChatRecoveryQueued
          ? this.restoreLeadChatSession()
          : Promise.resolve();
        void Promise.allSettled([
          this.loadAuthorizedWorkspaceData(),
          this.leadPulse.start(),
          this.loadRecentLeadChats(),
          recovery,
        ]);
      }
    }).catch((error) => {
      this.workspaceStartupError.set(
        error instanceof Error ? error.message : 'Your workspace could not be loaded.',
      );
    });
  }

  protected async login(): Promise<void> {
    if (!this.loginIdentifier().trim() || !this.loginPassword()) {
      this.loginError.set('Enter your username/email and password.');
      return;
    }

    this.loginLoading.set(true);
    this.loginError.set('');
    this.workspaceStartupError.set('');
    try {
      const user = await this.auth.login(
        this.loginIdentifier().trim(),
        this.loginPassword(),
        this.loginRememberMe(),
      );
      this.scheduleIdleLock();
      this.applyAuthenticatedRole(user);
      this.navigateTo('overview');
      this.showToast(`Good to see you, ${this.userFirstName()}.`);
      if (!user.mustChangePassword) {
        if (!this.tenantContext.current()) await this.initializeTenantContext();
        void Promise.allSettled([
          this.loadAuthorizedWorkspaceData(),
          this.leadPulse.start(),
          this.loadRecentLeadChats(),
        ]);
      }
      this.loginPassword.set('');
      this.loginPasswordVisible.set(false);
      // Workspace loading may finish after the user has already switched tabs.
      // Preserve an accessible tab selected during login instead of restoring Overview.
      if (!this.canAccessPage(this.activePage())) this.navigateTo(this.firstAccessiblePage());
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Login failed.';
      if (this.auth.user() && !this.tenantContext.current()) this.workspaceStartupError.set(message);
      else this.loginError.set(message);
    } finally {
      this.loginLoading.set(false);
    }
  }

  protected async retryWorkspaceStartup(): Promise<void> {
    if (this.workspaceStartupLoading()) return;
    this.workspaceStartupLoading.set(true);
    this.workspaceStartupError.set('');
    try {
      await this.initializeTenantContext();
      void Promise.allSettled([
        this.loadAuthorizedWorkspaceData(),
        this.leadPulse.start(),
        this.loadRecentLeadChats(),
      ]);
    } catch (error) {
      this.workspaceStartupError.set(
        error instanceof Error ? error.message : 'Your workspace could not be loaded.',
      );
    } finally {
      this.workspaceStartupLoading.set(false);
    }
  }

  protected logout(): void {
    void this.leadPulse.stop();
    this.stopInboxPolling();
    this.stopCampaignSummaryPolling();
    this.auth.logout();
    if(this.idleTimer) window.clearTimeout(this.idleTimer);
    this.tenantContext.clear();
    this.workspaceStartupError.set('');
    this.resetOverviewCache();
    this.overviewCampaigns.set([]);
    this.overviewCampaignsLoadedAt = 0;
    this.overviewCampaignsLoading.set(true);
    this.overviewLoading.set(true);
    this.overviewLoaded.set(false);
    this.loginPassword.set('');
    this.loginPasswordVisible.set(false);
    this.newPassword.set('');
    this.confirmNewPassword.set('');
    this.passwordChangeError.set('');
    this.activePage.set('overview');
    window.sessionStorage.removeItem(this.activePageStorageKey);
    this.updateWorkspaceLocation({ page: null, settings: null, finder: null, offers: null });
    this.liveFeedRows.set([]);
    this.liveFeedTotalCount.set(0);
    this.prospectRows.set([]);
    this.prospectTotalCount.set(0);
    this.prospectAvailableTotalCount.set(0);
    this.unreadProspectIds.set(new Set());
    this.activityLogRows.set([]);
    this.activityLogTotalCount.set(0);
    this.workspaceUsers.set([]);
    this.selectedOwnerUserId.set('');
    this.workspaceUsersError.set('');
    this.settingsTab.set('account');
    this.scraperWebhookDraft.set('');
    this.sendEmailWebhookDraft.set('');
    this.backgroundServicesError.set('');
    this.notifications.set([]);
    this.notificationPanelOpen.set(false);
    this.newLeadSearch();
    this.leadChatRecentConversations.set([]);
    this.dailyEmailUsage.set(null);
    this.dailyEmailUsageError.set(false);
    this.mailboxes.set([]);
    this.websiteLeads.reset();
    this.inboxMessages.set([]);
    this.selectedInboxMailboxId.set('');
    this.selectedInboxMessage.set(null);
  }

  private scheduleIdleLock(): void {
    if(this.idleTimer) window.clearTimeout(this.idleTimer);
    this.idleTimer=window.setTimeout(() => this.lockSessionForIdle(),this.idleTimeoutMs);
  }

  private lockSessionForIdle(): void {
    void this.leadPulse.stop();
    this.stopInboxPolling();
    this.stopCampaignSummaryPolling();
    this.auth.lockForIdle();
    this.idlePassword.set('');
    this.idlePasswordVisible.set(false);
    this.idleUnlockError.set('');
  }

  protected async unlockIdleSession(): Promise<void> {
    if(this.idleUnlockLoading()||!this.idlePassword()) return;
    this.idleUnlockLoading.set(true);this.idleUnlockError.set('');
    try {
      await this.auth.reauthenticate(this.idlePassword());
      this.idlePassword.set('');
      this.scheduleIdleLock();
      await Promise.all([this.loadAuthorizedWorkspaceData(),this.leadPulse.start(),this.loadRecentLeadChats()]);
    } catch(error) {
      this.idleUnlockError.set(error instanceof Error?error.message:'The password is incorrect.');
    } finally { this.idleUnlockLoading.set(false); }
  }

  protected userInitials(): string {
    const name = this.auth.user()?.fullName || this.auth.user()?.username || 'User';
    return name
      .split(/\s+/)
      .slice(0, 2)
      .map((part) => part[0])
      .join('')
      .toUpperCase();
  }

  protected userDisplayName(): string {
    return this.auth.user()?.fullName || this.auth.user()?.username || 'User';
  }

  protected userFirstName(): string {
    return this.userDisplayName().trim().split(/\s+/)[0] || 'there';
  }

  protected async changeRequiredPassword(): Promise<void> {
    if (this.passwordChangeLoading()) return;
    if (!this.newPassword() || !this.confirmNewPassword()) {
      this.passwordChangeError.set('Enter and confirm your new password.');
      return;
    }
    if (this.newPassword() !== this.confirmNewPassword()) {
      this.passwordChangeError.set('New password and confirmation do not match.');
      return;
    }

    this.passwordChangeLoading.set(true);
    this.passwordChangeError.set('');
    try {
      const user = await this.auth.completeTemporaryPassword(this.newPassword());
      this.applyAuthenticatedRole(user);
      if (!this.tenantContext.current()) await this.initializeTenantContext();
      this.newPassword.set('');
      this.confirmNewPassword.set('');
      this.showNewPassword.set(false);
      this.showConfirmNewPassword.set(false);
      if (this.leadChatRecoveryQueued && !this.hasModule('Prospect Finder')) {
        this.newLeadSearch();
      }
      const restoreSavedLeadChat = this.leadChatRecoveryQueued;
      const recovery = restoreSavedLeadChat ? this.restoreLeadChatSession() : Promise.resolve();
      await Promise.all([
        this.loadAuthorizedWorkspaceData(),
        this.leadPulse.start(),
        this.loadRecentLeadChats(),
        recovery,
      ]);
      if (!restoreSavedLeadChat) this.navigateTo(this.firstAccessiblePage());
      this.showToast('Password changed successfully');
    } catch (error) {
      this.passwordChangeError.set(
        error instanceof Error ? error.message : 'Password change failed.',
      );
    } finally {
      this.passwordChangeLoading.set(false);
    }
  }

  private applyAuthenticatedRole(user: AuthUser | null): void {
    this.currentUserRole.set(this.resolveUserRole(user?.roles ?? []));
  }

  private async refreshActivePermissions(): Promise<void> {
    if (this.permissionRefreshInFlight || !this.auth.user() || this.auth.idleLocked() || !this.tenantContext.current()) return;
    this.permissionRefreshInFlight = true;
    const previousModules = [...(this.auth.user()?.modules ?? [])].sort().join('|');
    const previousRole = this.currentUserRole();
    try {
      await this.auth.refreshSession();
      const context = await this.tenantContext.refreshCurrent();
      this.applyAgencyBranding(context.companyName, context.logoDataUrl, context.theme);
      const nextRole = context.isSuperAdmin
        ? 'Super Admin'
        : this.resolveUserRole(context.role ? [context.role] : this.auth.user()?.roles ?? []);
      this.currentUserRole.set(nextRole);
      this.auth.user.update((user) => (user ? { ...user, modules: context.modules } : user));
      const nextModules = [...context.modules].sort().join('|');
      if (previousModules === nextModules && previousRole === nextRole) return;

      if (!this.hasModule('Inbox')) this.stopInboxPolling();
      if (!this.hasModule('Campaigns')) this.stopCampaignSummaryPolling();
      if (!this.canAccessPage(this.activePage())) this.navigateTo(this.firstAccessiblePage());
      await this.loadAuthorizedWorkspaceData();
      this.showToast('Your access permissions were updated');
    } catch {
      // A transient refresh failure should not interrupt the active workspace.
    } finally {
      this.permissionRefreshInFlight = false;
    }
  }
  private async initializeTenantContext(): Promise<void> {
    const context = await this.tenantContext.initialize(this.currentUserRole() === 'Super Admin');
    this.applyAgencyBranding(context.companyName, context.logoDataUrl, context.theme);
    if (this.currentUserRole() !== 'Super Admin') {
      const roles = context.role ? [context.role] : [];
      this.currentUserRole.set(this.resolveUserRole(roles));
    }
    this.auth.user.update((user) => (user ? { ...user, modules: context.modules } : user));
  }

  private resolveUserRole(roles: string[]): UserRole {
    const role = ['super_admin', 'company_admin', 'admin', 'manager', 'agent', 'viewer'].find(
      (candidate) => roles.includes(candidate),
    );
    const roleMap: Record<string, UserRole> = {
      super_admin: 'Super Admin',
      company_admin: 'Admin',
      admin: 'Admin',
      manager: 'User',
      agent: 'User',
      viewer: 'User',
    };
    return roleMap[role ?? ''] ?? 'User';
  }

  protected hasModule(module: UserModule): boolean {
    if(module === 'Website Leads') return this.websiteLeads.enabled();
    if (this.currentUserRole() === 'Super Admin') return true;
    const moduleCodes: Record<UserModule, string> = {
      'Live Feed': 'live_feed',
      Overview: 'overview',
      Prospects: 'prospects',
      Campaigns: 'campaigns',
      'Website Leads': 'website_leads',
      DND: 'dnd',
      Offers: 'offers',
      'Offer Approvals': 'offer_approvals',
      Inbox: 'inbox',
      'Prospect Finder': 'scraper',
      'Activity Logs': 'activity_logs',
      Settings: 'settings',
      'Settings: Agency Setup': 'settings_account',
      'Settings: User Management': 'settings_users',
      'Settings: Connected Mailboxes': 'settings_mailboxes',
      'Settings: Background Services': 'settings_background_services',
    };
    return this.auth.user()?.modules?.includes(moduleCodes[module]) ?? false;
  }

  private canAccessPage(page: Page): boolean {
    if (page === 'dnd-emails') return this.canViewDndEmails();
    if (page === 'settings') return this.hasAnySettingsAccess();
    const pageModules: Record<Page, UserModule> = {
      overview: 'Overview',
      'live-feed': 'Live Feed',
      prospects: 'Prospects',
      campaigns: 'Campaigns',
      'website-leads': 'Website Leads',
      'dnd-emails': 'DND',
      offers: 'Offers',
      'inbox-placement': 'Inbox',
      scraper: 'Prospect Finder',
      'activity-logs': 'Activity Logs',
      settings: 'Settings',
    };
    return this.hasModule(pageModules[page]);
  }

  private firstAccessiblePage(): Page {
    const pages: Page[] = [
      'overview',
      'prospects',
      'campaigns',
      'dnd-emails',
      'inbox-placement',
      'scraper',
      'activity-logs',
      'settings',
    ];
    return pages.find((page) => this.canAccessPage(page)) ?? 'prospects';
  }

  private async loadAuthorizedWorkspaceData(): Promise<void> {
    await this.websiteLeads.refreshCapability();
    const requests: Promise<void>[] = [this.loadNotifications()];
    if (this.hasModule('Overview')) requests.push(this.loadOverview());
    if (this.hasModule('Campaigns')) requests.push(this.loadCampaignSummary());
    if (this.hasModule('Prospects')) requests.push(this.loadProspects());
    if (this.hasModule('Prospects')) requests.push(this.loadOffers());
    if (this.hasModule('Prospect Finder')) requests.push(this.loadLeadChatQuota());
    if (this.hasModule('Inbox')) requests.push(this.startInboxPolling());
    if (this.hasModule('Campaigns')) requests.push(this.loadDailyEmailUsage());
    if (this.hasModule('Campaigns')) this.startCampaignSummaryPolling();
    if (this.canManageUsers() && !this.workspaceUsers().length)
      requests.push(this.loadWorkspaceUsers());
    if (!this.canAccessPage(this.activePage())) {
      const page = this.firstAccessiblePage();
      this.navigateTo(page);
    }
    await Promise.all(requests);
  }

  private refreshRealtimeData(): void {
    if (!this.auth.user()) return;
    if (this.hasModule('Prospects')) void this.loadProspects();
    if (this.activePage() === 'overview') {
      void this.loadOverview(true);
      void this.loadCampaignSummary(true);
    }
  }

  protected navigateTo(page: Page): void {
    if (page === 'live-feed' || page === 'offers') page = 'prospects';
    if (!this.canAccessPage(page)) return;
    if (page === 'overview' && !this.overviewLoaded()) this.overviewLoading.set(true);
    this.activePage.set(page);
    window.sessionStorage.setItem(this.activePageStorageKey, page);
    this.mobileMenuOpen.set(false);
    this.companySwitcherOpen.set(false);
    this.notificationPanelOpen.set(false);
    if (page === 'overview') {
      void this.loadOverview();
      void this.loadCampaignSummary();
    }
    if (page === 'prospects') {
      void this.loadProspects().then(() => this.acknowledgeNewProspects());
    }
    if (page === 'activity-logs') void this.loadActivityLogs();
    if (page === 'campaigns') void this.loadDailyEmailUsage();
    if (page === 'scraper') void this.loadLeadChatQuota();
    if (page === 'inbox-placement') {
      if ('Notification' in window && Notification.permission === 'default')
        void Notification.requestPermission();
      void this.loadInboxWorkspace();
    }
    if (page === 'dnd-emails') void this.loadDndEmails();
    if (page === 'settings') this.settingsTab.set(this.firstAccessibleSettingsTab());
    this.updateWorkspaceLocation({
      page: page === 'overview' ? null : page,
      settings: page === 'settings' && this.settingsTab() !== 'account' ? this.settingsTab() : null,
      finder: page === 'scraper' && this.scraperTab() !== 'single' ? this.scraperTab() : null,
      offers: page === 'prospects' && this.offersTab() !== 'library' ? this.offersTab() : null,
    });
  }

  private updateWorkspaceLocation(values: Record<string, string | null>): void {
    const url = new URL(window.location.href);
    for (const [key, value] of Object.entries(values)) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`);
  }

  private overviewDateKey(value: Date): string {
    const year = value.getFullYear();
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');

    return `${year}-${month}-${day}`;
  }

  private parseOverviewDateKey(value: string): Date | null {
    const [year, month, day] = value.split('-').map(Number);
    if (!year || !month || !day) return null;
    const date = new Date(year, month - 1, day);
    date.setHours(0, 0, 0, 0);
    return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day
      ? date
      : null;
  }

  private overviewDateBounds(range = this.overviewRange()) {
    const today = new Date();
    today.setHours(0, 0, 0, 0);

    if (range.preset === 'custom') {
      const customFrom = this.parseOverviewDateKey(range.from) ?? today;
      const customTo = this.parseOverviewDateKey(range.to) ?? today;
      const from = customFrom <= customTo ? customFrom : customTo;
      const to = customFrom <= customTo ? customTo : customFrom;
      return {
        from,
        to,
        fromKey: this.overviewDateKey(from),
        toKey: this.overviewDateKey(to),
        days: Math.round((to.getTime() - from.getTime()) / 86_400_000) + 1,
      };
    }

    const from = new Date(today);
    from.setDate(from.getDate() - (Number(range.preset) - 1));
    return {
      from,
      to: today,
      fromKey: this.overviewDateKey(from),
      toKey: this.overviewDateKey(today),
      days: Number(range.preset),
    };
  }

  private formatOverviewDate(value: string): string {
    const date = this.parseOverviewDateKey(value);
    return date?.toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    }) ?? value;
  }

  private overviewActivityBucket(days: number): OverviewActivityBucket {
    if (days <= 90) return 'day';
    if (days <= 365) return 'week';
    return 'month';
  }

  private overviewActivityKey(value: Date, bucket: OverviewActivityBucket): string {
    if (bucket === 'day') return this.overviewDateKey(value);
    if (bucket === 'month') {
      return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}`;
    }

    const monday = new Date(value);
    const day = monday.getDay() || 7;
    monday.setDate(monday.getDate() - day + 1);
    return this.overviewDateKey(monday);
  }

  private createOverviewActivityPoints(from: Date, to: Date, bucket: OverviewActivityBucket) {
    const points: Array<{
      date: Date;
      key: string;
      label: string;
      prospects: number;
      sent: number;
      opened: number;
    }> = [];
    const cursor = new Date(from);

    if (bucket === 'week') {
      const day = cursor.getDay() || 7;
      cursor.setDate(cursor.getDate() - day + 1);
    } else if (bucket === 'month') {
      cursor.setDate(1);
    }

    while (cursor <= to) {
      const date = new Date(cursor);
      const label = bucket === 'month'
        ? date.toLocaleDateString('en-US', { month: 'short', year: 'numeric' })
        : date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
      points.push({
        date,
        key: this.overviewActivityKey(date, bucket),
        label,
        prospects: 0,
        sent: 0,
        opened: 0,
      });

      if (bucket === 'day') cursor.setDate(cursor.getDate() + 1);
      else if (bucket === 'week') cursor.setDate(cursor.getDate() + 7);
      else cursor.setMonth(cursor.getMonth() + 1);
    }

    return points;
  }

  private toOverviewRankingRows(rows: OverviewRanking[]) {
    const max = rows[0]?.value || 1;
    return rows.map(row => ({
      label: row.label,
      value: row.value,
      percent: Math.max(18, row.value / max * 100),
    }));
  }

  protected selectOverviewRange(value: string): void {
    if (!['7', '30', '90', 'custom'].includes(value)) return;
    const preset = value as OverviewRangePreset;

    if (preset === 'custom') {
      const bounds = this.overviewDateBounds();
      this.overviewCustomFrom.set(bounds.fromKey);
      this.overviewCustomTo.set(bounds.toKey);
      this.overviewCustomRangeError.set('');
      this.overviewRangeEditorOpen.set(true);
      return;
    }

    this.overviewRangeSelection.set(preset);
    this.overviewRange.set({ preset });
    this.overviewCustomFrom.set('');
    this.overviewCustomTo.set('');
    this.overviewRangeEditorOpen.set(false);
    this.overviewCustomRangeError.set('');
    this.reloadDateRangePage();
  }

  protected applyOverviewCustomRange(): void {
    const bounds = this.overviewDateBounds();
    const from = this.overviewCustomFrom() || bounds.fromKey;
    const to = this.overviewCustomTo() || bounds.toKey;
    if (!this.parseOverviewDateKey(from) || !this.parseOverviewDateKey(to) || from > to) {
      this.overviewCustomRangeError.set('Choose a valid start and end date.');
      return;
    }

    this.overviewRange.set({ preset: 'custom', from, to });
    this.overviewRangeSelection.set('custom');
    this.overviewRangeEditorOpen.set(false);
    this.overviewCustomRangeError.set('');
    this.reloadDateRangePage();
  }

  protected clearOverviewDateRange(): void {
    this.overviewRange.set({ preset: '30' });
    this.overviewRangeSelection.set('30');
    this.overviewCustomFrom.set('');
    this.overviewCustomTo.set('');
    this.overviewRangeEditorOpen.set(false);
    this.overviewCustomRangeError.set('');
    this.reloadDateRangePage();
  }

  protected toggleIdlePasswordVisibility(): void {
    this.idlePasswordVisible.update((visible) => !visible);
  }

  private reloadDateRangePage(): void {
    this.prospectCurrentPage.set(1);
    if (this.activePage() === 'overview') void this.loadOverview();
    if (this.activePage() === 'prospects') void this.loadProspects();
  }

  protected setOverviewCustomFrom(value: string): void {
    this.overviewCustomFrom.set(value);
  }

  protected setOverviewCustomTo(value: string): void {
    this.overviewCustomTo.set(value);
  }

  protected setOverviewCustomFromDate(value: Date | null): void {
    this.setOverviewCustomFrom(value ? this.overviewDateKey(value) : '');
  }

  protected setOverviewCustomToDate(value: Date | null): void {
    this.setOverviewCustomTo(value ? this.overviewDateKey(value) : '');
  }

  protected refreshOverview(): void {
    if (!this.overviewLoading()) void this.loadOverview(true);
    void this.loadCampaignSummary(true);
  }

  protected openOverviewDetail(page: 'prospects' | 'dnd-emails' | 'scraper'): void {
    if (this.canAccessPage(page)) this.navigateTo(page);
  }

  private overviewCacheKey(): string {
    const bounds = this.overviewDateBounds();
    return [
      this.tenantContext.current()?.companyId ?? 'unknown-company',
      this.selectedOwnerUserId() || 'all-owners',
      bounds.fromKey,
      bounds.toKey,
    ].join(':');
  }

  private applyOverview(data: ProspectOverviewResponse): void {
    this.overviewLoaded.set(true);
    this.overviewProspects.set(data.prospects);
    this.overviewActivityRows.set(data.activity ?? []);
    this.overviewTotal.set(data.totalCount);
    this.overviewQueued.set(data.queuedCount);
    this.overviewSent.set(data.sentCount);
    this.overviewOpened.set(data.openedCount);
    this.overviewCampaignSent.set(data.campaignSentCount ?? 0);
    this.overviewCampaignOpened.set(data.campaignOpenCount ?? 0);
    this.overviewCampaignReplies.set(data.campaignReplyCount ?? 0);
    this.overviewMapPoints.set(data.mapPoints);
    this.overviewMapOmitted.set(data.omittedCount);
    this.overviewCategoryRows.set(data.categories ?? []);
    this.overviewCityRows.set(data.cities ?? []);
  }

  private clearOverviewCache(): void {
    this.overviewCache.clear();
  }

  private clearOverviewData(): void {
    this.overviewProspects.set([]);
    this.overviewActivityRows.set([]);
    this.overviewTotal.set(0);
    this.overviewQueued.set(0);
    this.overviewSent.set(0);
    this.overviewOpened.set(0);
    this.overviewCampaignSent.set(0);
    this.overviewCampaignOpened.set(0);
    this.overviewCampaignReplies.set(0);
    this.overviewMapPoints.set([]);
    this.overviewMapOmitted.set(0);
    this.overviewCategoryRows.set([]);
    this.overviewCityRows.set([]);
  }

  private resetOverviewCache(): void {
    this.clearOverviewCache();
    this.overviewInFlight.clear();
    this.overviewLoadSequence++;
    this.overviewLoaded.set(false);
  }

  private loadOverview(force = false): Promise<void> {
    if (!this.auth.user() || !this.hasModule('Overview')) {
      this.overviewLoading.set(false);
      return Promise.resolve();
    }

    const key = this.overviewCacheKey();
    const cached = this.overviewCache.get(key);
    const isFresh = cached && Date.now() - cached.loadedAt < this.overviewCacheTtlMs;
    if (cached) {
      this.applyOverview(cached.data);
      this.overviewLoading.set(false);
      if (!force && isFresh) return Promise.resolve();
    }

    const requestSequence = ++this.overviewLoadSequence;
    // Only cover the first load. Realtime events, campaign polling, and stale-cache
    // refreshes keep the existing dashboard visible while values update in place.
    const showInitialLoading = !this.overviewLoaded();
    if (showInitialLoading) {
      this.overviewLoading.set(true);
      this.clearOverviewData();
    }
    this.overviewError.set('');
    const bounds = this.overviewDateBounds();
    const ownerUserId = this.selectedOwnerUserId() || undefined;
    const request = this.prospectsApi
      .getOverview({ createdFrom: bounds.fromKey, createdTo: bounds.toKey, ownerUserId })
      .then(async (data) => {
        if (requestSequence !== this.overviewLoadSequence) return;
        this.overviewCache.set(key, { data, loadedAt: Date.now() });
        this.applyOverview(data);
        if (this.canViewDndEmails() && !this.dndEmails().length && !this.dndEmailsLoading())
          await this.loadDndEmails();
      })
      .catch(() => {
        if (requestSequence === this.overviewLoadSequence && showInitialLoading)
          this.overviewError.set('Overview data could not be loaded. Try refreshing the workspace.');
      })
      .finally(() => {
        if (requestSequence === this.overviewLoadSequence && showInitialLoading) this.overviewLoading.set(false);
        if (this.overviewInFlight.get(key) === request) this.overviewInFlight.delete(key);
      });

    this.overviewInFlight.set(key, request);
    return request;
  }

  private loadCampaignSummary(force = false): Promise<void> {
    if (!this.auth.user() || !this.hasModule('Campaigns')) {
      this.overviewCampaignsLoading.set(false);
      return Promise.resolve();
    }
    if (typeof this.campaignsApi.list !== 'function') {
      this.overviewCampaignsLoading.set(false);
      return Promise.resolve();
    }
    if (this.overviewCampaignsInFlight) return this.overviewCampaignsInFlight;
    if (!force && this.overviewCampaignsLoadedAt && Date.now() - this.overviewCampaignsLoadedAt < this.overviewCacheTtlMs)
      return Promise.resolve();

    if (!this.overviewCampaigns().length) this.overviewCampaignsLoading.set(true);
    const request = this.campaignsApi.list()
      .then((campaigns) => {
        this.overviewCampaigns.set(campaigns);
        this.overviewCampaignsLoadedAt = Date.now();
      })
      .catch(() => undefined)
      .finally(() => {
        this.overviewCampaignsLoading.set(false);
        this.overviewCampaignsInFlight = undefined;
      });
    this.overviewCampaignsInFlight = request;
    return request;
  }

  protected hasAnySettingsAccess(): boolean {
    return this.currentUserRole() === 'Super Admin' || [
      'Settings',
      'Settings: Agency Setup',
      'Settings: User Management',
      'Settings: Connected Mailboxes',
      'Settings: Background Services',
    ].some((module) => this.hasModule(module as UserModule));
  }

  protected canAccessSettingsTab(tab: SettingsTab): boolean {
    if (this.currentUserRole() === 'Super Admin') return true;
    if (tab === 'companies') return false;
    const modules: Record<Exclude<SettingsTab, 'companies'>, UserModule> = {
      account: 'Settings: Agency Setup',
      users: 'Settings: User Management',
      mailboxes: 'Settings: Connected Mailboxes',
      'background-services': 'Settings: Background Services',
    };
    return tab === 'account'
      ? this.hasModule('Settings') || this.hasModule(modules[tab])
      : this.hasModule(modules[tab]);
  }

  protected async selectAgencyLogo(event: Event): Promise<void> {
    const file = (event.target as HTMLInputElement).files?.[0];
    if (!file) return;
    if (!file.type.startsWith('image/') || file.size > 1024 * 1024) {
      this.agencySettingsError.set('Choose a PNG, JPG, WEBP, or SVG image no larger than 1 MB.');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => this.agencyLogoDataUrl.set(String(reader.result));
    reader.readAsDataURL(file);
  }

  protected async saveAgencySettings(): Promise<void> {
    if (this.agencySettingsSaving()) return;
    this.agencySettingsSaving.set(true);
    this.agencySettingsError.set('');
    try {
      const updated = await this.tenantContext.updateAgencySettings(
        this.agencyName().trim(), this.agencyLogoDataUrl(), this.agencyTheme());
      this.applyAgencyBranding(updated.name, updated.logoDataUrl, updated.theme);
      this.showToast('Agency setup updated for all users');
    } catch (error) {
      this.agencySettingsError.set(error instanceof Error ? error.message : 'Agency setup could not be saved.');
    } finally { this.agencySettingsSaving.set(false); }
  }

  protected previewAgencyTheme(theme: AgencyTheme): void {
    this.agencyTheme.set(theme);
    document.documentElement.dataset['agencyTheme'] = theme;
  }

  private applyAgencyBranding(name: string, logo: string | null, theme: AgencyTheme): void {
    this.agencyName.set(name);
    this.agencyLogoDataUrl.set(logo);
    this.agencyTheme.set(theme);
    document.documentElement.dataset['agencyTheme'] = theme;
    const companyId = this.tenantContext.selectedCompanyId;
    if (companyId) window.sessionStorage.setItem(`ecusa-agency-theme:${companyId}`, theme);
  }

  protected toggleOverviewCustomRange(): void {
    if (this.overviewRangeEditorOpen()) {
      this.overviewRangeEditorOpen.set(false);
      this.overviewCustomRangeError.set('');
      return;
    }

    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const currentRange = this.overviewDateBounds();
    const from = this.overviewCustomRangeActive()
      ? currentRange.fromKey
      : this.overviewDateKey(new Date(today.getFullYear(), today.getMonth(), 1));
    const to = this.overviewCustomRangeActive() ? currentRange.toKey : this.overviewDateKey(today);
    this.overviewCustomFrom.set(from);
    this.overviewCustomTo.set(to);
    this.overviewCustomRangeError.set('');
    this.overviewRangeEditorOpen.set(true);
  }

  @HostListener('document:click', ['$event'])
  protected closeOverviewRangeOnOutsideClick(event: MouseEvent): void {
    const target = event.target;
    if (
      this.companySwitcherOpen() &&
      !(target instanceof Element && target.closest('.company-switcher'))
    ) {
      this.companySwitcherOpen.set(false);
    }
    if (
      this.prospectColumnMenuOpen() &&
      !(target instanceof Element && target.closest('.prospect-column-picker'))
    ) {
      this.prospectColumnMenuOpen.set(false);
    }
    if (!this.overviewRangeEditorOpen()) return;
    if (target instanceof Element && target.closest('.overview-custom-range-control, .overview-date-panel')) return;
    this.overviewRangeEditorOpen.set(false);
    this.overviewCustomRangeError.set('');
  }

  private firstAccessibleSettingsTab(): SettingsTab {
    const tabs: SettingsTab[] = [
      'account', 'companies', 'users', 'mailboxes', 'background-services',
    ];
    return tabs.find((tab) => this.canAccessSettingsTab(tab)) ?? 'account';
  }

  protected setSettingsTab(tab: SettingsTab): void {
    if (!this.canAccessSettingsTab(tab)) return;

    this.settingsTab.set(tab);
    this.updateWorkspaceLocation({ settings: tab === 'account' ? null : tab });
    if (tab === 'users') void this.loadWorkspaceUsers();
    if (tab === 'companies') void this.loadCompanies();
    if (tab === 'mailboxes') void this.loadMailboxes();
    if (tab === 'background-services') void this.loadBackgroundServices();
  }

  protected moveSettingsTab(event: KeyboardEvent, currentTab: SettingsTab): void {
    const tabs: SettingsTab[] = [];
    if (this.canAccessSettingsTab('account')) tabs.push('account');
    if (this.currentUserRole() === 'Super Admin') tabs.push('companies');
    if (this.canAccessSettingsTab('users')) tabs.push('users');
    if (this.canAccessSettingsTab('mailboxes')) tabs.push('mailboxes');
    if (this.canAccessSettingsTab('background-services')) tabs.push('background-services');

    const currentIndex = tabs.indexOf(currentTab);
    let nextIndex = currentIndex;
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown')
      nextIndex = (currentIndex + 1) % tabs.length;
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp')
      nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = tabs.length - 1;
    else return;

    event.preventDefault();
    const nextTab = tabs[nextIndex];
    this.setSettingsTab(nextTab);
    queueMicrotask(() => document.getElementById(`settings-${nextTab}-tab`)?.focus());
  }

  protected toggleSidebar(): void {
    this.companySwitcherOpen.set(false);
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
    this.updateWorkspaceLocation({ finder: tab === 'single' ? null : tab });
  }

  protected sendLeadChatMessage(message = this.leadChatInput()): void {
    const normalizedMessage = message.trim();
    if (!normalizedMessage || this.leadChatComposerLocked()) return;
    const completedJob = this.leadChatJob();
    const completedState = this.leadChatState();
    if (completedJob && ['completed', 'partially_completed'].includes(completedState)) {
      this.leadChatMessages.update((messages) => [
        ...messages,
        {
          role: 'assistant',
          text: this.leadSearchCurrentActivity(),
          job: completedJob,
          prospectNames: this.leadSearchProspects().map((prospect) => prospect.name),
        },
      ]);
      this.leadChatState.set('collecting');
      this.leadChatJob.set(null);
      this.leadChatJobId.set(null);
      this.leadSearchProspects.set([]);
      this.pendingLeadSearchProspects.clear();
      window.sessionStorage.removeItem(this.leadChatJobStorageKey);
    }
    const request: LeadChatMessageRequest = {
      conversationId: this.leadChatConversationId(),
      clientMessageId: crypto.randomUUID(),
      message: normalizedMessage,
    };
    this.leadChatMessages.update((messages) => [
      ...messages,
      { role: 'user', text: normalizedMessage, clientMessageId: request.clientMessageId },
    ]);
    this.leadChatInput.set('');
    void this.submitLeadChatRequest(request);
  }

  protected retryLeadChatMessage(): void {
    const request = this.leadChatFailedMessage();
    if (!request || this.leadChatLoading()) return;
    void this.submitLeadChatRequest(request);
  }

  protected startLeadSearch(): void {
    this.sendLeadChatMessage('Start');
  }

  protected editLeadSearchPlan(): void {
    if (this.leadChatLoading() || this.leadChatState() !== 'awaiting_confirmation') return;
    setTimeout(() => document.querySelector<HTMLTextAreaElement>('#lead-chat-composer')?.focus());
  }

  protected requestNewLeadSearch(): void {
    if (!this.leadChatHasConversation()) {
      this.newLeadSearch();
      return;
    }
    this.leadChatNewSearchConfirmationOpen.set(true);
  }

  protected keepCurrentLeadSearch(): void {
    this.leadChatNewSearchConfirmationOpen.set(false);
  }

  protected confirmNewLeadSearch(): void {
    this.leadChatNewSearchConfirmationOpen.set(false);
    this.newLeadSearch();
  }

  protected leadChatMissingFieldLabel(field: string): string {
    return field.replaceAll('_', ' ').replace(/^./, (character) => character.toUpperCase());
  }

  protected handleLeadChatKeydown(event: KeyboardEvent, inputValue?: string): void {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!this.leadChatComposerLocked()) this.sendLeadChatMessage(inputValue);
  }

  protected newLeadSearch(): void {
    this.stopLeadChatJobPolling();
    this.leadChatRecoveryQueued = false;
    this.clearLeadChatRecoveryIds();
    this.leadChatMessages.set([]);
    this.leadChatInput.set('');
    this.leadChatConversationId.set(null);
    this.leadChatLoading.set(false);
    this.leadChatState.set('fresh');
    this.leadChatError.set('');
    this.leadChatStructuredRequest.set(null);
    this.leadChatMissingFields.set([]);
    this.leadChatJobId.set(null);
    this.leadChatFailedMessage.set(null);
    this.leadChatCanRetry.set(false);
    this.leadChatJob.set(null);
    this.leadChatRecoveryLoading.set(false);
    this.leadChatRecoveryError.set('');
    this.leadChatCancelConfirmationOpen.set(false);
    this.leadChatNewSearchConfirmationOpen.set(false);
    this.leadChatCancelling.set(false);
    this.leadChatCancelError.set('');
    this.leadSearchProspects.set([]);
    this.pendingLeadSearchProspects.clear();
    this.leadSearchActivityOverride.set('');
    if (this.leadSearchActivityTimer) clearTimeout(this.leadSearchActivityTimer);
    this.leadSearchActivityTimer = null;
  }

  protected viewLeadSearchResults(): void {
    this.navigateTo('prospects');
  }

  protected requestLeadSearchCancellation(): void {
    if (!this.leadChatJobCancellable() || !this.leadChatJobId()) return;
    this.leadChatCancelError.set('');
    this.leadChatCancelConfirmationOpen.set(true);
  }

  protected keepLeadSearchRunning(): void {
    if (this.leadChatCancelling()) return;
    this.leadChatCancelConfirmationOpen.set(false);
  }

  protected confirmLeadSearchCancellation(): void {
    if (this.leadChatCancelling()) return;
    const jobId = this.leadChatJobId();
    if (!jobId) return;
    this.leadChatCancelling.set(true);
    this.leadChatCancelError.set('');
    this.stopLeadChatJobPolling();
    void this.cancelLeadSearch(jobId);
  }

  protected retryLeadSearchCancellation(): void {
    if (this.leadChatCancelling()) return;
    const jobId = this.leadChatJobId();
    if (!jobId) return;
    this.leadChatCancelling.set(true);
    this.leadChatCancelError.set('');
    void this.cancelLeadSearch(jobId);
  }

  private async cancelLeadSearch(jobId: string): Promise<void> {
    try {
      const job = await this.leadChatApi.cancelJob(jobId);
      this.applyRecoveredJob(job);
      this.leadChatCancelConfirmationOpen.set(false);
    } catch (error) {
      if (error instanceof LeadChatRequestError && error.status === 401) {
        this.logout();
        return;
      }
      if (error instanceof LeadChatRequestError && error.status === 409) {
        try {
          this.applyRecoveredJob(await this.leadChatApi.getJob(jobId));
          this.leadChatCancelConfirmationOpen.set(false);
          return;
        } catch (recoveryError) {
          if (recoveryError instanceof LeadChatRequestError && recoveryError.status === 401) {
            this.logout();
            return;
          }
          this.leadChatCancelError.set('Could not restore the current search status.');
          this.leadChatCancelConfirmationOpen.set(false);
          return;
        }
      }
      this.leadChatCancelError.set(
        error instanceof LeadChatRequestError && error.status === 404
          ? 'This lead search could not be found. Restore your saved search or start a new one.'
          : 'Could not cancel the search.',
      );
      this.leadChatCancelConfirmationOpen.set(false);
      if (this.leadChatState() === 'job_created') this.startLeadChatJobPolling();
    } finally {
      this.leadChatCancelling.set(false);
    }
  }

  private async submitLeadChatRequest(request: LeadChatMessageRequest): Promise<void> {
    if (this.leadChatLoading()) return;
    this.leadChatLoading.set(true);
    this.leadChatError.set('');
    this.leadChatFailedMessage.set(null);
    this.leadChatCanRetry.set(false);
    try {
      const response = await this.leadChatApi.sendMessage(request);
      if (response.state === 'job_created' && !response.jobId) {
        throw new LeadChatRequestError(
          'The lead search started without a job reference. Retry the confirmation.',
          502,
          true,
        );
      }
      this.leadChatConversationId.set(response.conversationId);
      window.sessionStorage.setItem(this.leadChatConversationStorageKey, response.conversationId);
      this.leadChatStructuredRequest.set(response.structuredRequest);
      this.leadChatMissingFields.set(response.missingFields);
      this.leadChatJobId.set(response.jobId);
      if (response.jobId) {
        window.sessionStorage.setItem(this.leadChatJobStorageKey, response.jobId);
        this.startLeadChatJobPolling();
        void this.resyncCurrentLeadChatJob();
        void this.loadLeadChatQuota();
      } else if (response.state !== 'job_created') {
        window.sessionStorage.removeItem(this.leadChatJobStorageKey);
      }
      this.leadChatState.set(this.normalizeLeadChatState(response.state));
      if (response.state !== 'job_created' && response.assistantMessage.trim()) {
        this.leadChatMessages.update((messages) => [
          ...messages,
          { role: 'assistant', text: response.assistantMessage },
        ]);
      }
      await this.loadRecentLeadChats();
    } catch (error) {
      if (error instanceof LeadChatRequestError && error.status === 401) {
        this.logout();
        return;
      }
      this.leadChatError.set(
        error instanceof Error ? error.message : 'Your message could not be sent.',
      );
      this.leadChatFailedMessage.set(request);
      this.leadChatCanRetry.set(error instanceof LeadChatRequestError && error.retryable);
    } finally {
      this.leadChatLoading.set(false);
    }
  }

  private normalizeLeadChatState(state: string): LeadChatState {
    const states: LeadChatState[] = [
      'collecting',
      'awaiting_confirmation',
      'job_created',
      'completed',
      'partially_completed',
      'failed',
      'cancelled',
      'expired',
    ];
    return states.includes(state as LeadChatState) ? (state as LeadChatState) : 'collecting';
  }

  protected async restoreLeadChatSession(): Promise<void> {
    if (this.leadChatRecoveryLoading() && !this.leadChatRecoveryQueued) return;
    const storedConversationId = window.sessionStorage.getItem(this.leadChatConversationStorageKey);
    const storedJobId = window.sessionStorage.getItem(this.leadChatJobStorageKey);
    if (!storedConversationId && !storedJobId) {
      this.leadChatRecoveryQueued = false;
      this.leadChatRecoveryLoading.set(false);
      return;
    }

    this.leadChatRecoveryQueued = false;
    this.leadChatRecoveryLoading.set(true);
    this.leadChatRecoveryError.set('');
    try {
      let recoveredJobId = storedJobId;
      let expired = false;
      if (storedConversationId) {
        const conversation = await this.leadChatApi.getConversation(storedConversationId);
        this.applyRecoveredConversation(conversation);
        recoveredJobId = conversation.jobId;
        if (!conversation.jobId && conversation.state !== 'job_created') {
          window.sessionStorage.removeItem(this.leadChatJobStorageKey);
        }
        expired = conversation.isExpired;
      }
      if (recoveredJobId && !expired) {
        const job = await this.leadChatApi.getJob(recoveredJobId);
        this.applyRecoveredJob(job);
        await this.resyncLeadSearchProspects(job);
      }
    } catch (error) {
      if (error instanceof LeadChatRequestError && error.status === 401) {
        this.logout();
        return;
      }
      if (error instanceof LeadChatRequestError && error.status === 404) {
        this.newLeadSearch();
        return;
      }
      this.leadChatRecoveryError.set('Could not restore your lead search.');
    } finally {
      this.leadChatRecoveryLoading.set(false);
    }
  }

  private applyRecoveredConversation(conversation: LeadChatConversationResponse): void {
    this.leadChatConversationId.set(conversation.conversationId);
    this.leadChatMessages.set(
      conversation.messages
        .filter((message) => !this.isInternalJobConfirmation(message.content))
        .map((message) => ({
          role: message.role,
          text: message.content,
          job:
            message.jobId && message.jobStatus
              ? {
                  jobId: message.jobId,
                  status: message.jobStatus,
                  targetLeads: message.targetLeads ?? 0,
                  verifiedLeads: message.deliveredLeads ?? 0,
                  reservedLeads: message.deliveredLeads ?? 0,
                  deliveredLeads: message.deliveredLeads ?? 0,
                  serperRequests: 0,
                  currentZip: null,
                  totalZips: 0,
                  exhaustedZips: 0,
                  failureSummary: null,
                }
              : undefined,
        })),
    );
    this.leadChatStructuredRequest.set(conversation.structuredRequest);
    this.leadChatMissingFields.set(conversation.missingFields);
    this.leadChatJobId.set(conversation.jobId);
    this.leadChatState.set(
      conversation.isExpired ? 'expired' : this.normalizeLeadChatState(conversation.state),
    );
    window.sessionStorage.setItem(this.leadChatConversationStorageKey, conversation.conversationId);
    if (conversation.jobId) {
      window.sessionStorage.setItem(this.leadChatJobStorageKey, conversation.jobId);
    }
  }

  protected async openRecentLeadChat(conversationId: string): Promise<void> {
    if (conversationId === this.leadChatConversationId() || this.leadChatRecoveryLoading()) return;
    if (this.leadChatJobCancellable()) {
      this.showToast('Finish or cancel the active search before switching chats');
      return;
    }
    this.newLeadSearch();
    window.sessionStorage.setItem(this.leadChatConversationStorageKey, conversationId);
    await this.restoreLeadChatSession();
  }

  protected async loadRecentLeadChats(): Promise<void> {
    if (!this.auth.user() || !this.hasModule('Prospect Finder') || this.leadChatRecentsLoading())
      return;
    this.leadChatRecentsLoading.set(true);
    this.leadChatRecentsError.set('');
    try {
      this.leadChatRecentConversations.set(await this.leadChatApi.getConversations());
    } catch (error) {
      if (error instanceof LeadChatRequestError && error.status === 401) {
        this.logout();
        return;
      }
      this.leadChatRecentsError.set('Recent chats could not be loaded.');
    } finally {
      this.leadChatRecentsLoading.set(false);
    }
  }

  private applyRecoveredJob(job: LeadChatJobResponse): void {
    this.leadChatJobId.set(job.jobId);
    window.sessionStorage.setItem(this.leadChatJobStorageKey, job.jobId);
    this.applyLeadChatJobSnapshot(job);
  }

  private isInternalJobConfirmation(message: string): boolean {
    return /^Request confirmed\. Job [0-9a-f-]+ was created\.$/i.test(message.trim());
  }

  private applyLeadChatJobSnapshot(job: LeadChatProgressSnapshot): void {
    const terminalStates: LeadChatState[] = [
      'completed',
      'partially_completed',
      'failed',
      'cancelled',
    ];
    const currentJob = this.leadChatJob();
    if (
      currentJob?.jobId === job.jobId &&
      terminalStates.includes(this.leadChatState()) &&
      !terminalStates.includes(job.status as LeadChatState)
    ) {
      return;
    }
    this.leadChatJob.set(job);
    this.leadChatState.set(
      terminalStates.includes(job.status as LeadChatState)
        ? (job.status as LeadChatState)
        : 'job_created',
    );
    if (terminalStates.includes(job.status as LeadChatState)) {
      this.stopLeadChatJobPolling();
    } else {
      this.startLeadChatJobPolling();
    }
    this.flushPendingLeadSearchProspects();
  }

  private handleLeadSearchJobProgress(event: LeadSearchJobProgressEvent): void {
    if (event.jobId !== this.leadChatJobId()) return;
    this.applyLeadChatJobSnapshot({ ...event, updatedAt: event.occurredAt });
    if (event.deliveredLeads > this.leadSearchDisplayedCount()) {
      void this.resyncLeadSearchProspects({ ...event, updatedAt: event.occurredAt }, true);
    }
    if (['completed', 'partially_completed', 'failed', 'cancelled'].includes(event.status)) {
      void this.loadLeadChatQuota();
    }
  }

  private startLeadChatJobPolling(): void {
    if (this.leadChatJobPollTimer || !this.leadChatJobId()) return;
    this.ngZone.runOutsideAngular(() => {
      this.leadChatJobPollTimer = setTimeout(
        () => this.ngZone.run(() => void this.pollCurrentLeadChatJob()),
        this.leadChatJobPollIntervalMs,
      );
    });
  }

  private stopLeadChatJobPolling(): void {
    if (this.leadChatJobPollTimer) clearTimeout(this.leadChatJobPollTimer);
    this.leadChatJobPollTimer = null;
  }

  private async pollCurrentLeadChatJob(): Promise<void> {
    this.leadChatJobPollTimer = null;
    const jobId = this.leadChatJobId();
    if (!jobId || this.leadChatState() !== 'job_created') return;
    if (this.leadChatJobPollInFlight) {
      this.startLeadChatJobPolling();
      return;
    }

    this.leadChatJobPollInFlight = true;
    try {
      const job = await this.leadChatApi.getJob(jobId);
      if (jobId !== this.leadChatJobId()) return;
      this.applyRecoveredJob(job);
      await this.resyncLeadSearchProspects(job, true);
      if (['completed', 'partially_completed', 'failed', 'cancelled'].includes(job.status)) {
        await this.loadLeadChatQuota();
      }
      this.leadChatRecoveryError.set('');
    } catch (error) {
      if (error instanceof LeadChatRequestError && error.status === 401) {
        this.logout();
        return;
      }
      // SignalR may still be connected, so a transient polling failure should not
      // replace useful job progress with an error state.
    } finally {
      this.leadChatJobPollInFlight = false;
      if (jobId === this.leadChatJobId() && this.leadChatState() === 'job_created') {
        this.startLeadChatJobPolling();
      }
    }
  }

  private async resyncCurrentLeadChatJob(): Promise<void> {
    const jobId = this.leadChatJobId();
    if (!jobId || this.leadChatRecoveryLoading()) return;
    try {
      const job = await this.leadChatApi.getJob(jobId);
      this.applyRecoveredJob(job);
      await this.resyncLeadSearchProspects(job, true);
      this.leadChatRecoveryError.set('');
    } catch (error) {
      if (error instanceof LeadChatRequestError && error.status === 401) {
        this.logout();
        return;
      }
      if (error instanceof LeadChatRequestError && error.status === 404) {
        this.newLeadSearch();
        return;
      }
      this.leadChatRecoveryError.set('Could not restore your lead search.');
    }
  }

  protected async loadDailyEmailUsage(): Promise<void> {
    if (!this.auth.user() || !this.hasModule('Campaigns') || this.dailyEmailUsageLoading()) return;
    this.dailyEmailUsageLoading.set(true);
    this.dailyEmailUsageError.set(false);
    try {
      this.dailyEmailUsage.set(await this.campaignsApi.dailyEmailUsage());
    } catch {
      this.dailyEmailUsageError.set(true);
    } finally {
      this.dailyEmailUsageLoading.set(false);
    }
  }

  protected async loadLeadChatQuota(): Promise<void> {
    if (!this.auth.user() || !this.hasModule('Prospect Finder') || this.leadChatQuotaLoading())
      return;
    this.leadChatQuotaLoading.set(true);
    this.leadChatQuotaError.set(false);
    try {
      this.leadChatQuota.set(await this.leadChatApi.getQuota());
    } catch (error) {
      if (error instanceof LeadChatRequestError && error.status === 401) {
        this.logout();
        return;
      }
      this.leadChatQuotaError.set(true);
    } finally {
      this.leadChatQuotaLoading.set(false);
    }
  }

  private async resyncLeadSearchProspects(
    job: LeadChatProgressSnapshot,
    announceNew = false,
  ): Promise<void> {
    const since = job.startedAt || job.createdAt;
    if (!since || job.deliveredLeads < 1) return;
    try {
      const page = await this.prospectsApi.getPage(1, 100, {
        createdFrom: since.slice(0, 10),
      });
      const exactMatches = page.items.filter((prospect) => prospect.sourceJobId === job.jobId);
      const requestZips = new Set(this.leadChatStructuredRequest()?.zipCodes ?? []);
      const sinceTime = Date.parse(since);
      const fallbackMatches = page.items.filter(
        (prospect) =>
          !prospect.sourceJobId &&
          Date.parse(prospect.createdAt) >= sinceTime &&
          (!requestZips.size || (!!prospect.zipcode && requestZips.has(prospect.zipcode))),
      );
      const matches = (exactMatches.length ? exactMatches : fallbackMatches)
        .filter(
          (prospect, index, items) => items.findIndex((item) => item.id === prospect.id) === index,
        )
        .slice(0, job.deliveredLeads);
      const previousIds = new Set(this.leadSearchProspects().map((prospect) => prospect.id));
      this.leadSearchProspects.set(matches);
      for (const prospect of matches.filter((item) => !previousIds.has(item.id))) {
        this.pendingLeadSearchProspects.delete(prospect.id);
        if (announceNew) {
          this.announceProspect(prospect);
        }
      }
    } catch {
      // Job progress remains authoritative if result recovery is temporarily unavailable.
    }
  }

  private clearLeadChatRecoveryIds(): void {
    window.sessionStorage.removeItem(this.leadChatConversationStorageKey);
    window.sessionStorage.removeItem(this.leadChatJobStorageKey);
  }

  protected selectScraperFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;

    if (!/\.(csv|xlsx)$/i.test(file.name)) {
      input.value = '';
      this.scraperFileName.set('');
      this.scraperFile.set(null);
      this.bulkScrapeTotal.set(0);
      this.showToast('Choose a CSV or Excel (.xlsx) file');
      return;
    }

    this.scraperFileName.set(file.name);
    this.scraperFile.set(file);
    this.bulkScrapeTotal.set(0);
  }

  protected async startBulkScrape(): Promise<void> {
    const file = this.scraperFile();
    if (!file || this.bulkScrapeLoading()) return;

    let zipCodes: string[] = [];
    this.bulkScrapeLoading.set(true);
    this.bulkScrapeTotal.set(0);
    try {
      zipCodes = await this.readBulkZipCodes(file);
      if (!zipCodes.length) {
        throw new Error('No valid ZIP codes were found in the selected file');
      }

      this.bulkScrapeTotal.set(zipCodes.length);
      const activity: Omit<ScraperRunActivity, 'state'> = {
        mode: 'bulk_import',
        zipCount: zipCodes.length,
        zipCodes,
        businessType: this.scraperBusinessType(),
        fileName: file.name,
      };
      await this.recordScraperActivity({ ...activity, state: 'started' });
      await this.sendScraperWebhook({
        mode: 'bulk_import',
        zipCodes,
        businessType: this.scraperBusinessType(),
        fileName: file.name,
        requestedAt: new Date().toISOString(),
      });
      await this.recordScraperActivity({ ...activity, state: 'completed' });
      this.showToast(`${zipCodes.length} ZIP codes sent to the scraper in one request`);
    } catch (error) {
      await this.recordScraperActivity({
        mode: 'bulk_import',
        state: 'failed',
        zipCount: zipCodes.length,
        zipCodes,
        businessType: this.scraperBusinessType(),
        fileName: file.name,
        errorMessage: error instanceof Error ? error.message : 'Unknown bulk import error',
      });
      this.showToast(
        error instanceof Error ? error.message : 'Could not process the ZIP code file',
      );
    } finally {
      this.bulkScrapeLoading.set(false);
    }
  }

  private async readBulkZipCodes(file: File): Promise<string[]> {
    let rows: unknown[][];

    if (/\.xlsx$/i.test(file.name)) {
      const { readSheet } = await import('read-excel-file/browser');
      rows = (await readSheet(file)) as unknown[][];
    } else {
      const text = (await file.text()).replace(/^\uFEFF/, '');
      rows = text
        .split(/\r?\n/)
        .filter((line) => line.trim())
        .map((line) => line.split(/[,;\t]/));
    }

    return this.extractZipCodes(rows);
  }

  private extractZipCodes(rows: unknown[][]): string[] {
    const zipHeaders = new Set(['zip', 'zipcode', 'postal', 'postalcode']);
    let zipColumn = -1;
    let firstDataRow = 0;

    for (let rowIndex = 0; rowIndex < Math.min(rows.length, 10); rowIndex++) {
      const columnIndex = rows[rowIndex].findIndex((cell) =>
        zipHeaders.has(
          String(cell ?? '')
            .toLowerCase()
            .replace(/[^a-z]/g, ''),
        ),
      );
      if (columnIndex >= 0) {
        zipColumn = columnIndex;
        firstDataRow = rowIndex + 1;
        break;
      }
    }

    const cells =
      zipColumn >= 0
        ? rows.slice(firstDataRow).map((row) => row[zipColumn])
        : rows.flatMap((row) => row);
    const zipCodes = new Set<string>();

    for (const cell of cells) {
      if (cell === null || cell === undefined) continue;
      const value = String(cell)
        .trim()
        .replace(/^["']|["']$/g, '');
      const match = value.match(/^(\d{1,5})(?:-\d{4})?$/);
      if (match) zipCodes.add(match[1].padStart(5, '0'));
    }

    return [...zipCodes];
  }

  private async sendScraperWebhook(payload: Record<string, string | string[]>): Promise<void> {
    await this.backgroundServicesApi.dispatchScraper(payload);
  }

  protected toggleScheduledScraping(): void {
    this.scraperScheduledEnabled.update((enabled) => !enabled);
    this.showToast(`Automatic scraping ${this.scraperScheduledEnabled() ? 'enabled' : 'paused'}`);
  }

  protected runScheduledScrape(): void {
    void this.recordScraperActivity({
      mode: 'scheduled',
      state: 'started',
      zipCount: 0,
      schedule: this.scraperSchedule(),
      businessType: this.scraperBusinessType(),
    });
    this.showToast('Manual scraping job queued');
  }

  private async recordScraperActivity(activity: ScraperRunActivity): Promise<void> {
    try {
      await this.activityLogsApi.recordScraperRun(activity);
      if (this.activePage() === 'activity-logs') await this.loadActivityLogs();
    } catch {
      // Scraping should remain available if activity logging is temporarily unavailable.
    }
  }

  protected applyFilters(): void {
    if (!this.isValidDateRange(this.liveOpenedFrom(), this.liveOpenedTo())) {
      this.showToast('Open date From cannot be after To');
      return;
    }
    if (!this.isValidDateRange(this.liveCreatedFrom(), this.liveCreatedTo())) {
      this.showToast('Created date From cannot be after To');
      return;
    }
    this.appliedLiveDateFilters.set({
      openedFrom: this.liveOpenedFrom(),
      openedTo: this.liveOpenedTo(),
      createdFrom: this.liveCreatedFrom(),
      createdTo: this.liveCreatedTo(),
    });
    this.currentPage.set(1);
    this.filterOpen.set(false);
    void this.loadLiveFeed();
  }

  protected toggleFilterPanel(): void {
    this.filterOpen.update((value) => !value);
  }

  protected selectLiveSearchField(field: LiveFeedSearchField): void {
    this.liveSearchField.set(field);
    if (this.liveSearchTerm().trim()) this.applyLiveSearch();
  }

  protected updateLiveSearchTerm(value: string): void {
    this.liveSearchTerm.set(value);
    clearTimeout(this.liveSearchTimer);
    this.liveSearchTimer = setTimeout(() => this.applyLiveSearch(), 300);
  }

  protected applyLiveSearch(): void {
    clearTimeout(this.liveSearchTimer);
    this.liveSearchTimer = undefined;
    this.currentPage.set(1);
    void this.loadLiveFeed();
  }

  protected selectProspectSearchField(field: LeadSearchField): void {
    this.prospectSearchField.set(field);
    if (this.prospectSearchTerm().trim()) this.applyProspectSearch();
  }

  protected updateProspectSearchTerm(value: string): void {
    this.prospectSearchTerm.set(value);
    clearTimeout(this.prospectSearchTimer);
    this.prospectSearchTimer = setTimeout(() => this.applyProspectSearch(), 300);
  }

  protected openProspectSearch(): void {
    this.prospectSearchOpen.set(true);
    this.prospectCommandSearchTerm.set('');
    this.prospectCommandSearchRows.set([]);
    this.prospectCommandSearchCount.set(0);
    this.prospectCommandSearchError.set('');
  }

  protected closeProspectSearch(): void {
    this.prospectSearchOpen.set(false);
    clearTimeout(this.prospectCommandSearchTimer);
    ++this.prospectCommandSearchSequence;
  }

  protected updateProspectCommandSearchTerm(value: string): void {
    this.prospectCommandSearchTerm.set(value);
    clearTimeout(this.prospectCommandSearchTimer);
    if (!value.trim()) {
      ++this.prospectCommandSearchSequence;
      this.prospectCommandSearchRows.set([]);
      this.prospectCommandSearchCount.set(0);
      this.prospectCommandSearchLoading.set(false);
      return;
    }
    this.prospectCommandSearchTimer = setTimeout(() => void this.searchProspectCommand(), 300);
  }

  protected async searchProspectCommand(): Promise<void> {
    const search = this.prospectCommandSearchTerm().trim();
    if (!search) return;
    const sequence = ++this.prospectCommandSearchSequence;
    this.prospectCommandSearchLoading.set(true);
    this.prospectCommandSearchError.set('');
    try {
      let result: ProspectsPage;
      try {
        result = await this.prospectsApi.getPage(1, 8, {
          searchField: 'all',
          search,
          ownerUserId: this.selectedOwnerUserId() || undefined,
        });
      } catch {
        result = await this.prospectsApi.getPage(1, 8, {
          searchField: 'name',
          search,
          ownerUserId: this.selectedOwnerUserId() || undefined,
        });
      }
      if (sequence !== this.prospectCommandSearchSequence) return;
      this.prospectCommandSearchRows.set(result.items.map((item) => this.mapProspect(item)));
      this.prospectCommandSearchCount.set(result.totalCount);
    } catch {
      if (sequence !== this.prospectCommandSearchSequence) return;
      this.prospectCommandSearchRows.set([]);
      this.prospectCommandSearchCount.set(0);
      this.prospectCommandSearchError.set('Search is unavailable. Please try again.');
    } finally {
      if (sequence === this.prospectCommandSearchSequence)
        this.prospectCommandSearchLoading.set(false);
    }
  }

  protected selectProspectSearchResult(prospect: ProspectRow): void {
    this.closeProspectSearch();
    this.prospectSearchField.set('id');
    this.prospectSearchTerm.set(String(prospect.id));
    this.prospectCurrentPage.set(1);
    this.prospectRows.set([prospect]);
    this.prospectTotalCount.set(1);
    this.selectedProspectHighlightId.set(prospect.id);
    clearTimeout(this.selectedProspectHighlightTimer);
    this.selectedProspectHighlightTimer = setTimeout(
      () => this.selectedProspectHighlightId.set(null),
      2500,
    );
    setTimeout(() => {
      document
        .querySelector(`[data-prospect-id="${prospect.id}"]`)
        ?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
  }

  @HostListener('document:keydown', ['$event'])
  protected handleProspectSearchShortcut(event: KeyboardEvent): void {
    if (event.key === 'Escape' && this.companySwitcherOpen()) {
      event.preventDefault();
      this.companySwitcherOpen.set(false);
      return;
    }
    const target = event.target as HTMLElement | null;
    const isTyping = target?.matches('input, textarea, select') || target?.isContentEditable;
    if (event.key === '/' && this.activePage() === 'prospects' && !isTyping) {
      event.preventDefault();
      this.openProspectSearch();
    }
  }

  protected applyProspectSearch(): void {
    clearTimeout(this.prospectSearchTimer);
    this.prospectSearchTimer = undefined;
    this.prospectCurrentPage.set(1);
    void this.loadProspects();
  }

  protected searchPlaceholder(field: LeadSearchField): string {
    if (field === 'all') return 'Search by name, email, phone, type, or location';
    const label = field === 'id' ? 'ID' : field;
    return `Search by ${label}...`;
  }

  protected toggleEmailNotifications(): void {
    this.emailNotifications.update((value) => !value);
  }

  protected toggleLiveNotifications(): void {
    this.liveNotifications.update((value) => !value);
  }

  protected toggleNotificationPanel(): void {
    this.notificationPanelOpen.update((open) => !open);
  }

  protected async markAllNotificationsRead(): Promise<void> {
    try {
      await this.notificationsApi.markAllRead();
      this.notifications.update((items) => items.map((item) => ({ ...item, read: true })));
      this.notificationUnreadCount.set(0);
    } catch {
      this.showToast('Notifications could not be marked as read');
    }
  }

  protected async clearNotifications(): Promise<void> {
    try {
      await this.notificationsApi.dismissAll();
      this.notifications.set([]);
      this.notificationUnreadCount.set(0);
      this.notificationPanelOpen.set(false);
    } catch {
      this.showToast('Notifications could not be cleared');
    }
  }

  protected replayNotification(notification: AppNotification): void {
    this.notificationPanelOpen.set(false);
    if (!notification.read) {
      this.notifications.update((items) =>
        items.map((item) => item.id === notification.id ? { ...item, read: true } : item),
      );
      this.notificationUnreadCount.update((count) => Math.max(0, count - 1));
      void this.notificationsApi.markRead(notification.id).catch(() => this.loadNotifications());
    }
    this.showToast(notification.message);
  }

  private handleProspectCreated(event: LeadPulseEvent<ApiProspect>): void {
    this.clearOverviewCache();
    if (this.activePage() === 'overview') void this.loadOverview(true);
    this.unreadProspectIds.update((ids) => {
      const updated = new Set(ids);
      updated.add(event.record.id);
      return updated;
    });
    const canInsertDirectly =
      this.prospectCurrentPage() === 1 &&
      !this.prospectSearchTerm().trim() &&
      this.overviewRange().preset !== 'custom';
    const alreadyVisible = this.prospectRows().some((prospect) => prospect.id === event.record.id);
    if (canInsertDirectly && !alreadyVisible) {
      this.prospectRows.update((prospects) =>
        [this.mapProspect(event.record), ...prospects].slice(0, this.prospectPageSize()),
      );
      this.prospectTotalCount.update((count) => count + 1);
    } else if (this.hasModule('Prospects')) {
      void this.loadProspects();
    }
    if (this.activePage() === 'prospects') this.acknowledgeNewProspects();
    const belongsToVisibleSearch = !!event.jobId && event.jobId === this.leadChatJobId();
    if (belongsToVisibleSearch) {
      if (this.leadSearchProspects().some((prospect) => prospect.id === event.record.id)) return;
      this.pendingLeadSearchProspects.set(event.record.id, event);
      this.flushPendingLeadSearchProspects();
      return;
    }
  }

  private flushPendingLeadSearchProspects(): void {
    const job = this.leadChatJob();
    if (!job || job.jobId !== this.leadChatJobId()) return;
    let available = Math.max(0, job.deliveredLeads - this.leadSearchProspects().length);
    if (!available) return;
    for (const [prospectId, event] of this.pendingLeadSearchProspects) {
      if (!available) break;
      this.pendingLeadSearchProspects.delete(prospectId);
      if (this.leadSearchProspects().some((prospect) => prospect.id === prospectId)) continue;
      this.leadSearchProspects.update((prospects) =>
        [...prospects, event.record].slice(-Math.max(job.targetLeads, 10)),
      );
      this.announceProspect(event.record);
      available -= 1;
    }
  }

  private announceProspect(prospect: ApiProspect): void {
    this.leadSearchActivityOverride.set(`Added ${prospect.name}`);
    if (this.leadSearchActivityTimer) clearTimeout(this.leadSearchActivityTimer);
    this.leadSearchActivityTimer = setTimeout(() => {
      this.leadSearchActivityOverride.set('');
      this.leadSearchActivityTimer = null;
    }, 1800);
  }

  private async loadNotifications(): Promise<void> {
    try {
      const page = await this.notificationsApi.getPage();
      this.notifications.set(page.items);
      this.notificationUnreadCount.set(page.unreadCount);
    } catch {
      // Notification availability must not block the rest of the workspace.
    }
  }

  private resetNotificationView(): void {
    this.notifications.set([]);
    this.notificationUnreadCount.set(0);
    this.notificationPanelOpen.set(false);
  }

  private handleNotificationCreated(event: LeadPulseEvent<AppNotification>): void {
    if (this.notifications().some((notification) => notification.id === event.record.id)) return;
    this.notifications.update((items) => [event.record, ...items].slice(0, 50));
    if (!event.record.read) this.notificationUnreadCount.update((count) => count + 1);
    if (this.liveNotifications()) this.showToast(event.record.message);
  }

  protected isNewProspect(prospectId: number): boolean {
    return this.unreadProspectIds().has(prospectId);
  }

  private acknowledgeNewProspects(): void {
    if (this.prospectHighlightTimer) clearTimeout(this.prospectHighlightTimer);
    if (!this.unreadProspectIds().size) return;
    this.prospectHighlightTimer = setTimeout(() => {
      this.unreadProspectIds.set(new Set());
      this.prospectHighlightTimer = undefined;
    }, 2_000);
  }

  protected async saveBackgroundServices(): Promise<void> {
    if (!this.canAccessSettingsTab('background-services') || this.backgroundServicesSaving()) return;

    const scraperWebhookUrl = this.scraperWebhookDraft().trim();
    const sendEmailWebhookUrl = this.sendEmailWebhookDraft().trim();
    if (!this.isValidWebhookUrl(scraperWebhookUrl)) {
      this.backgroundServicesError.set('Enter a valid HTTP or HTTPS Scraper webhook URL.');
      return;
    }
    if (!this.isValidWebhookUrl(sendEmailWebhookUrl)) {
      this.backgroundServicesError.set('Enter a valid HTTP or HTTPS Send Email webhook URL.');
      return;
    }

    this.backgroundServicesSaving.set(true);
    this.backgroundServicesError.set('');
    try {
      const configuration = await this.backgroundServicesApi.updateConfiguration({
        scraperWebhookUrl,
        sendEmailWebhookUrl,
        discoveryProvider: this.scraperDiscoveryProvider(),
        googlePlacesBaseUrl: this.scraperGoogleUrl(),
        googlePlacesApiKey: this.scraperPrepped(this.scraperGoogleKey()),
        serperBaseUrl: this.scraperSerperUrl(),
        serperApiKey: this.scraperPrepped(this.scraperSerperKey()),
        intentProvider: this.scraperIntentProvider(),
        primaryBaseUrl: this.scraperPrimaryUrl(),
        primaryModel: this.scraperPrimaryModel(),
        primaryApiKey: this.scraperPrepped(this.scraperPrimaryKey()),
        fallbackProvider: this.scraperFallbackProvider(),
        fallbackBaseUrl: this.scraperFallbackUrl(),
        fallbackModel: this.scraperFallbackModel(),
        fallbackApiKey: this.scraperPrepped(this.scraperFallbackKey()),
      });
      this.applyBackgroundServicesConfiguration(configuration);
      this.showToast('Background service webhooks updated');
    } catch (error) {
      this.backgroundServicesError.set(
        error instanceof Error ? error.message : 'Background service settings could not be saved.',
      );
    } finally {
      this.backgroundServicesSaving.set(false);
    }
  }

  protected async testScraperGoogleKey(inputValue?: string): Promise<void> {
    if (!this.canAccessSettingsTab('background-services') || this.scraperGoogleKeyTesting()) return;
    const apiKey = (inputValue ?? this.scraperGoogleKey()).trim();
    if (!apiKey) {
      this.scraperGoogleKeyTestResult.set({
        valid: false,
        message: 'Paste a new Google Places API key before testing.',
      });
      return;
    }

    this.scraperGoogleKey.set(apiKey);
    this.scraperGoogleKeyTesting.set(true);
    this.scraperGoogleKeyTestResult.set(null);
    try {
      const result = await this.backgroundServicesApi.testGooglePlacesApiKey(apiKey);
      this.scraperGoogleKeyTestResult.set({ valid: result.valid, message: result.message });
    } catch (error) {
      this.scraperGoogleKeyTestResult.set({
        valid: false,
        message: error instanceof Error ? error.message : 'The API key test failed.',
      });
    } finally {
      this.scraperGoogleKeyTesting.set(false);
    }
  }

  private async loadBackgroundServices(): Promise<void> {
    if (!this.canAccessSettingsTab('background-services') || this.backgroundServicesLoading()) return;

    this.backgroundServicesLoading.set(true);
    this.backgroundServicesError.set('');
    try {
      const configuration = await this.backgroundServicesApi.getConfiguration();
      this.applyBackgroundServicesConfiguration(configuration);
    } catch (error) {
      this.backgroundServicesError.set(
        error instanceof Error ? error.message : 'Background service settings could not be loaded.',
      );
    } finally {
      this.backgroundServicesLoading.set(false);
    }
  }

  private async loadMailboxes(): Promise<void> {
    if (!this.canAccessSettingsTab('mailboxes') || this.mailboxesLoading()) return;
    this.mailboxesLoading.set(true);
    this.mailboxError.set('');
    try { this.mailboxes.set(await this.mailboxesApi.list(true)); }
    catch (error) {
      const message=error instanceof Error ? error.message : 'Mailboxes could not be loaded.';
      this.mailboxError.set('');
      this.showToast(message,'error');
    } finally { this.mailboxesLoading.set(false); }
  }

  protected async loadInboxWorkspace(): Promise<void> {
    await this.refreshInbox(false, true);
  }

  private async startInboxPolling(): Promise<void> {
    if (this.inboxPollTimer) return;
    await this.refreshInbox(false, false);
    this.ngZone.runOutsideAngular(() => {
      this.inboxPollTimer = window.setInterval(
        () => this.ngZone.run(() => void this.refreshInbox(true, false)),
        30_000,
      );
    });
  }

  private stopInboxPolling(): void {
    this.inboxWorkspaceRequestId++;
    this.inboxMessageRequestId++;
    this.mailboxesApi.clearInboxCache();
    this.inboxLoading.set(false);
    this.inboxPageCount=1;
    if (this.inboxPollTimer) window.clearInterval(this.inboxPollTimer);
    this.inboxPollTimer = undefined;
    this.inboxPollInFlight = false;
    this.lastPolledMailboxId = '';
    this.knownInboxMessageIds.clear();
  }

  private startCampaignSummaryPolling(): void {
    if (this.campaignSummaryPollTimer) return;
    this.campaignSummaryPollTimer = window.setInterval(() => {
      if (this.activePage() === 'overview' && this.auth.user())
        void this.loadCampaignSummary(true);
    }, 30_000);
  }

  private stopCampaignSummaryPolling(): void {
    if (this.campaignSummaryPollTimer) window.clearInterval(this.campaignSummaryPollTimer);
    this.campaignSummaryPollTimer = undefined;
  }

  private inboxWorkspaceRequestId = 0;
  private inboxPageCount = 1;
  protected readonly inboxHasMore = signal(false);
  protected readonly inboxSyncStatus = signal('');

  protected async loadMoreInbox(): Promise<void> {
    if (this.inboxPollInFlight || !this.inboxHasMore()) return;
    this.inboxPageCount++;
    await this.refreshInbox(false, false);
  }

  private async refreshInbox(notifyNew: boolean, showLoading: boolean): Promise<void> {
    if (this.inboxPollInFlight || !this.auth.user()) return;
    const requestId = ++this.inboxWorkspaceRequestId;
    this.inboxPollInFlight = true;
    if (showLoading) this.inboxLoading.set(true);
    this.inboxError.set('');
    try {
      const mailboxes = await this.mailboxesApi.list();
      if (requestId !== this.inboxWorkspaceRequestId) return;
      this.mailboxes.update(current => mailboxes.map(mailbox => {
        const checked = current.find(item => item.id === mailbox.id);
        return checked && checked.connectivityStatus !== 'unchecked'
          ? { ...mailbox, connectivityStatus: checked.connectivityStatus, connectivityIssue: checked.connectivityIssue }
          : mailbox;
      }));
      const connected = mailboxes.filter(item => item.status === 'connected');
      const selected = this.selectedInboxMailboxId() === 'all' ? 'all'
        : connected.some(item => item.id === this.selectedInboxMailboxId()) ? this.selectedInboxMailboxId()
        : connected.length > 1 ? 'all' : connected[0]?.id ?? '';
      this.selectedInboxMailboxId.set(selected);
      if (!selected) {
        this.inboxMessages.set([]);this.selectedInboxMessage.set(null);this.inboxSyncStatus.set('');return;
      }
      const previousMode=this.mailboxesApi.databaseEnabled();
      const workspace = await this.mailboxesApi.workspace(selected);
      if(previousMode!==workspace.databaseEnabled){
        this.inboxMessageRequestId++;this.selectedInboxMessage.set(null);this.inboxMessages.set([]);
        this.composeOpen.set(false);this.composeReplyToId.set(null);
        this.knownInboxMessageIds.clear();this.lastPolledMailboxId='';
      }
      let messages: MailboxMessageSummary[];
      if (workspace.databaseEnabled) {
        messages = workspace.items;
        let page = workspace;
        for (let index = 1; index < this.inboxPageCount && page.hasMore; index++) {
          const last = page.items.at(-1);
          if (!last) break;
          page = await this.mailboxesApi.workspace(selected,last.receivedAt,last.id);
          messages = [...messages,...page.items];
        }
        this.inboxHasMore.set(page.hasMore);
        const error = workspace.sync.find(state => state.lastError)?.lastError;
        this.inboxSyncStatus.set(error || (workspace.sync.some(state => !state.initialSyncComplete)
          ? 'Syncing mailbox history in the background?' : ''));
      } else {
        this.inboxHasMore.set(false);this.inboxSyncStatus.set('');
        const selectedMailboxes = selected === 'all' ? connected : connected.filter(item => item.id === selected);
        messages = (await Promise.all(selectedMailboxes.map(async mailbox =>
          (await this.mailboxesApi.messages(mailbox.id)).map(message => ({...message,mailboxId:mailbox.id,mailboxEmail:mailbox.emailAddress})),
        ))).flat();
      }
      if (requestId !== this.inboxWorkspaceRequestId) return;
      messages.sort((left,right) => Date.parse(right.receivedAt)-Date.parse(left.receivedAt) || right.id-left.id);
      const newUnread = this.lastPolledMailboxId === selected && notifyNew
        ? messages.filter(message => !message.isRead && !this.knownInboxMessageIds.has(message.mailboxId+':'+message.id)) : [];
      this.inboxMessages.set(messages);
      this.lastPolledMailboxId = selected;
      this.knownInboxMessageIds = new Set(messages.map(message => message.mailboxId+':'+message.id));
      if (!this.selectedInboxMessage() && messages[0]) void this.openInboxMessage(messages[0]);
      if (newUnread.length) this.notifyNewInboxMessages(newUnread);
    } catch (error) {
      if (requestId !== this.inboxWorkspaceRequestId) return;
      if (error instanceof MailboxRequestError && error.status === 409) this.stopInboxPolling();
      this.inboxError.set(error instanceof Error ? error.message : 'Inbox could not be loaded.');
    } finally {
      if (requestId === this.inboxWorkspaceRequestId) {this.inboxPollInFlight=false;this.inboxLoading.set(false);}
    }
  }

  private notifyNewInboxMessages(messages: MailboxMessageSummary[]): void {
    const label = messages.length === 1 ? 'New email received' : `${messages.length} new emails received`;
    this.showToast(label);
    if ('Notification' in window && Notification.permission === 'granted') {
      const first = messages[0];
      new Notification(label, {
        body: messages.length === 1 ? `${first.from}: ${first.subject}` : 'Open Inbox to review them.',
        tag: `inbox-${this.selectedInboxMailboxId()}`,
      });
    }
  }

  protected async selectInboxMailbox(id: string): Promise<void> {
    this.inboxPageCount=1;
    this.inboxWorkspaceRequestId++;
    this.inboxPollInFlight=false;
    this.inboxMessageRequestId++;
    this.inboxMessageLoading.set(false);
    this.selectedInboxMailboxId.set(id);
    this.selectedInboxMessage.set(null);
    this.lastPolledMailboxId = '';
    this.knownInboxMessageIds.clear();
    await this.loadInboxWorkspace();
  }

  protected async openInboxMessage(message: Pick<MailboxMessageSummary,'id'|'mailboxId'|'mailboxEmail'>, background = false): Promise<void> {
    const requestId = ++this.inboxMessageRequestId;
    const mailboxId = message.mailboxId || this.selectedInboxMailboxId();
    const cached = this.mailboxesApi.cachedMessage(mailboxId,message.id);
    const current = this.selectedInboxMessage();
    if (cached) this.selectedInboxMessage.set({...cached,mailboxId,mailboxEmail:message.mailboxEmail,isRead:true});
    const keepVisible = cached || (background && current?.id===message.id && current.mailboxId===mailboxId);
    this.inboxMessageLoading.set(!keepVisible);
    this.inboxError.set('');
    try {
      const opened = {...(await this.mailboxesApi.message(mailboxId,message.id)),mailboxId,mailboxEmail:message.mailboxEmail};
      if (requestId !== this.inboxMessageRequestId) return;
      this.selectedInboxMessage.set(opened);
      this.inboxMessages.update(items => items.map(item => item.id===message.id && item.mailboxId===mailboxId ? {...item,isRead:true}:item));
    } catch (error) {
      if (requestId !== this.inboxMessageRequestId) return;
      if (error instanceof MailboxRequestError && error.status===404) {
        this.selectedInboxMessage.set(null);
        this.inboxMessages.update(items => items.filter(item => item.id!==message.id || item.mailboxId!==mailboxId));
        this.mailboxesApi.invalidateMailbox(mailboxId);
      }
      this.inboxError.set(error instanceof Error ? error.message : 'Message could not be opened.');
    } finally {
      if (requestId === this.inboxMessageRequestId) this.inboxMessageLoading.set(false);
    }
  }

  protected openCompose(reply: MailboxMessage | null = null): void {
    this.inboxError.set('');
    this.composeReplyToId.set(reply?.id ?? null);
    this.composeMailboxId.set(reply?.mailboxId ?? (this.selectedInboxMailboxId()==='all'?'':this.selectedInboxMailboxId()));
    this.composeTo.set(reply ? this.replyAddress(reply.from) : '');
    this.composeSubject.set(
      reply ? (reply.subject.toLowerCase().startsWith('re:') ? reply.subject : `Re: ${reply.subject}`) : '',
    );
    this.composeBody.set('');
    this.composeOpen.set(true);
  }

  protected closeCompose(): void {
    if (!this.composeSending()) this.composeOpen.set(false);
  }

  protected async sendInboxMessage(): Promise<boolean> {
    const mailboxId=this.composeMailboxId() || this.selectedInboxMailboxId();
    if (this.composeSending() || !mailboxId || mailboxId==='all') return false;
    const storageMode=this.mailboxesApi.databaseEnabled();
    this.composeSending.set(true);
    this.inboxError.set('');
    const request = {
      to: this.composeTo().split(',').map((value) => value.trim()).filter(Boolean),
      cc: [],
      subject: this.composeSubject().trim(),
      body: this.composeBody(),
      replyToMessageId: this.composeReplyToId(),
    };
    try {
      const result = await this.mailboxesApi.sendMessage(mailboxId, request);
      if(storageMode!==this.mailboxesApi.databaseEnabled()){
        this.inboxError.set('Inbox mode changed during sending. Check the original conversation before sending again.');
        return false;
      }
      if (result && result.deliveryStatus !== 'sent') {
        const notice = result.deliveryStatus === 'failed'
          ? 'The mail server rejected authentication. Reconnect the mailbox before retrying.'
          : 'Delivery is not confirmed. Check the conversation before sending again; this request will not be resent automatically.';
        if (request.replyToMessageId) void this.openInboxMessage({id:request.replyToMessageId,mailboxId},true);
        this.inboxError.set(notice);
        return false;
      }
      this.composeOpen.set(false);
      this.selectedInboxMessage.update((message) =>
        message?.mailboxId === mailboxId && message.id === request.replyToMessageId
          ? { ...message, ...(message.threadMessages && result ? {threadMessages:[...message.threadMessages,{
              id:result.id,from:this.composeTo(),body:request.body,htmlBody:null,receivedAt:new Date().toISOString(),isOutgoing:true,deliveryStatus:'sent',
            }]} : {}), replies: [...(message.replies ?? []), {
              messageId: crypto.randomUUID(), body: request.body, sentAt: new Date().toISOString(),
            }] }
          : message,
      );
      const updated = this.selectedInboxMessage();
      if (updated?.mailboxId===mailboxId) this.mailboxesApi.rememberMessage(mailboxId,updated);
      this.showToast('Message sent');
      return true;
    } catch (error) {
      this.inboxError.set(error instanceof Error ? error.message : 'Message could not be sent.');
      return false;
    } finally {
      this.composeSending.set(false);
    }
  }

  private replyAddress(value: string): string {
    const match = value.match(/<([^>]+)>/);
    return (match?.[1] ?? value).trim();
  }

  private applyBackgroundServicesConfiguration(
    configuration: BackgroundServicesConfiguration,
  ): void {
    this.scraperServiceName.set(configuration.scraper.name);
    this.sendEmailServiceName.set(configuration.sendEmail.name);
    this.scraperWebhookDraft.set(configuration.scraper.webhookUrl);
    this.sendEmailWebhookDraft.set(configuration.sendEmail.webhookUrl);
    this.scraperWebhookUpdatedAt.set(configuration.scraper.updatedAt);
    this.sendEmailWebhookUpdatedAt.set(configuration.sendEmail.updatedAt);
    const c = configuration.scraperConfiguration;
    if (!c) return;
    this.scraperDiscoveryProvider.set(c.discoveryProvider);
    this.scraperIntentProvider.set(c.intentProvider);
    this.scraperPrimaryModel.set(c.primaryModel ?? '');
    this.scraperFallbackProvider.set(c.fallbackProvider ?? '');
    this.scraperFallbackModel.set(c.fallbackModel ?? '');
    this.scraperGoogleUrl.set(c.googlePlacesBaseUrl ?? 'https://places.googleapis.com/v1');
    this.scraperSerperUrl.set(c.serperBaseUrl ?? 'https://google.serper.dev');
    this.scraperPrimaryUrl.set(c.primaryBaseUrl ?? '');
    this.scraperFallbackUrl.set(c.fallbackBaseUrl ?? '');
    this.scraperGoogleKeyConfigured.set(c.googlePlacesApiKeyConfigured);
    this.scraperGoogleKey.set('');
    this.scraperGoogleKeyTestResult.set(null);
    this.scraperSerperKey.set(c.serperApiKeyConfigured ? '••••••••' : '');
    this.scraperPrimaryKey.set(c.primaryApiKeyConfigured ? '••••••••' : '');
    this.scraperFallbackKey.set(c.fallbackApiKeyConfigured ? '••••••••' : '');
  }

  private scraperPrepped(value: string): string {
    return value.includes('•') ? '' : value.trim();
  }

  protected scraperModelOptions(provider: string): string[] {
    return this.scraperAiModels[provider] ?? [];
  }
  protected selectPrimaryAiProvider(provider: string): void {
    this.scraperIntentProvider.set(provider);
    const models = this.scraperModelOptions(provider);
    if (!models.includes(this.scraperPrimaryModel())) this.scraperPrimaryModel.set(models[0] ?? '');
    this.scraperPrimaryUrl.set(this.scraperDefaultAiUrl(provider));
  }
  protected selectFallbackAiProvider(provider: string): void {
    this.scraperFallbackProvider.set(provider);
    const models = this.scraperModelOptions(provider);
    if (!models.includes(this.scraperFallbackModel()))
      this.scraperFallbackModel.set(models[0] ?? '');
    this.scraperFallbackUrl.set(this.scraperDefaultAiUrl(provider));
  }
  private scraperDefaultAiUrl(provider: string): string {
    if (provider === 'groq') return 'https://api.groq.com/openai/v1';
    if (provider === 'gemini') return 'https://generativelanguage.googleapis.com/v1beta';
    if (provider === 'ollama') return 'https://ollama.com';
    return '';
  }

  private isValidWebhookUrl(value: string): boolean {
    try {
      const url = new URL(value);
      return (url.protocol === 'http:' || url.protocol === 'https:') && Boolean(url.hostname);
    } catch {
      return false;
    }
  }

  protected openUserEditor(user: WorkspaceUser): void {
    this.selectedManagedUser.set(user);
    this.userEditorRole.set(user.role);
    this.userEditorStatus.set(user.status === 'Suspended' ? 'Suspended' : 'Active');
    this.userEditorDailyProspectLimit.set(user.dailyProspectLimit);
    this.userEditorModules.set([...user.modules]);
    this.userEditorError.set('');
  }

  protected workspaceUserDisplayId(id: string): string {
    return `USR-${id.split('-')[0].toUpperCase()}`;
  }

  protected closeUserEditor(): void {
    if (this.userEditorSaving()) return;
    this.selectedManagedUser.set(null);
    this.userEditorError.set('');
  }

  protected changeUserEditorRole(role: UserRole): void {
    this.userEditorRole.set(role);
    if (role === 'Super Admin' || role === 'Admin')
      this.userEditorModules.set([...this.availableUserModules, ...this.availableSettingsModules]);
    else this.userEditorModules.update((modules) => modules.filter((module) => this.userCanReceiveModule(module)));
  }

  protected toggleUserModule(module: UserModule): void {
    if (this.userEditorRole() === 'Super Admin') return;
    this.userEditorModules.update((modules) =>
      this.toggleModuleSelection(modules, module, this.userEditorRole()));
  }

  private toggleModuleSelection(
    modules: UserModule[], module: UserModule, role: UserRole,
  ): UserModule[] {
    if (role === 'User' && !this.userCanReceiveModule(module)) return modules;
    if (modules.includes(module)) {
      if (module === 'Settings')
        return modules.filter((item) => item !== module && !this.availableSettingsModules.includes(item));
      return modules.filter((item) => item !== module);
    }
    if (module === 'Settings') {
      const submodules = role === 'User'
        ? this.availableSettingsModules.filter((item) => this.userCanReceiveModule(item))
        : this.availableSettingsModules;
      return [...new Set([...modules, module, ...submodules])];
    }
    if (this.availableSettingsModules.includes(module) && !modules.includes('Settings'))
      return [...modules, 'Settings', module];
    return [...modules, module];
  }

  protected async saveUserSettings(): Promise<void> {
    const selected = this.selectedManagedUser();
    if (!selected || this.userEditorSaving()) return;
    if (!this.userEditorModules().length) {
      this.userEditorError.set('Select at least one visible module.');
      return;
    }
    if (!this.validDailyProspectLimit(this.userEditorDailyProspectLimit())) {
      this.userEditorError.set(
        'Daily prospect limit must be between 1 and 100,000, or blank for unlimited.',
      );
      return;
    }

    this.userEditorSaving.set(true);
    this.userEditorError.set('');
    try {
      const updated = await this.workspaceUsersApi.update(selected.id, {
        role: this.roleCode(this.userEditorRole()),
        isActive: this.userEditorStatus() === 'Active',
        dailyProspectLimit: this.userEditorDailyProspectLimit(),
        modules: this.userEditorModules().map((module) => this.moduleCode(module)),
      });
      const mapped = this.mapWorkspaceUser(updated);
      this.workspaceUsers.update((users) =>
        users.map((user) => (user.id === mapped.id ? mapped : user)),
      );
      this.selectedManagedUser.set(null);
      this.showToast('User settings updated');
    } catch (error) {
      this.userEditorError.set(error instanceof Error ? error.message : 'User update failed.');
    } finally {
      this.userEditorSaving.set(false);
    }
  }

  protected async resetUserPassword(user: WorkspaceUser): Promise<void> {
    if (this.resettingUserId()) return;
    this.resettingUserId.set(user.id);
    try {
      const result = await this.workspaceUsersApi.resetPassword(user.id);
      this.temporaryCredentials.set({
        username: user.username,
        password: result.temporaryPassword,
        reason: 'reset',
      });
    } catch (error) {
      this.showToast(error instanceof Error ? error.message : 'Password reset failed.');
    } finally {
      this.resettingUserId.set(null);
    }
  }

  protected openAddUserForm(): void {
    this.addUserFullName.set('');
    this.addUserUsername.set('');
    this.addUserEmail.set('');
    this.addUserRole.set('User');
    this.addUserStatus.set('Active');
    this.addUserDailyProspectLimit.set(null);
    this.addUserModules.set(['Overview', 'Prospects', 'Campaigns', 'DND', 'Inbox', 'Prospect Finder']);
    this.addUserError.set('');
    this.addUserOpen.set(true);
  }

  protected closeAddUserForm(): void {
    if (this.addUserSaving()) return;
    this.addUserOpen.set(false);
    this.addUserError.set('');
  }

  protected changeAddUserRole(role: UserRole): void {
    this.addUserRole.set(role);
    this.addUserModules.set(this.defaultModulesForRole(role));
  }

  protected toggleAddUserModule(module: UserModule): void {
    if (this.addUserRole() === 'Super Admin') return;
    this.addUserModules.update((modules) =>
      this.toggleModuleSelection(modules, module, this.addUserRole()));
  }

  protected async createWorkspaceUser(): Promise<void> {
    if (this.addUserSaving()) return;
    if (
      !this.addUserFullName().trim() ||
      !this.addUserUsername().trim() ||
      !this.addUserEmail().trim()
    ) {
      this.addUserError.set('Full name, username, and email are required.');
      return;
    }
    if (!this.addUserModules().length) {
      this.addUserError.set('Select at least one visible module.');
      return;
    }
    if (!this.validDailyProspectLimit(this.addUserDailyProspectLimit())) {
      this.addUserError.set(
        'Daily prospect limit must be between 1 and 100,000, or blank for unlimited.',
      );
      return;
    }

    this.addUserSaving.set(true);
    this.addUserError.set('');
    try {
      const result = await this.workspaceUsersApi.create({
        fullName: this.addUserFullName().trim(),
        username: this.addUserUsername().trim(),
        email: this.addUserEmail().trim(),
        role: this.roleCode(this.addUserRole()),
        isActive: this.addUserStatus() === 'Active',
        dailyProspectLimit: this.addUserDailyProspectLimit(),
        modules: this.addUserModules().map((module) => this.moduleCode(module)),
      });
      const created = this.mapWorkspaceUser(result.user);
      this.workspaceUsers.update((users) =>
        [...users, created].sort((left, right) => left.name.localeCompare(right.name)),
      );
      this.addUserOpen.set(false);
      this.temporaryCredentials.set({
        username: created.username,
        password: result.temporaryPassword,
        reason: 'created',
      });
    } catch (error) {
      this.addUserError.set(error instanceof Error ? error.message : 'User creation failed.');
    } finally {
      this.addUserSaving.set(false);
    }
  }

  protected closeTemporaryCredentials(): void {
    this.temporaryCredentials.set(null);
  }

  protected async copyTemporaryCredentials(credentials: TemporaryCredentials): Promise<void> {
    try {
      await navigator.clipboard.writeText(
        `Username: ${credentials.username}\nTemporary password: ${credentials.password}`,
      );
      this.showToast('Temporary credentials copied');
    } catch {
      this.showToast('Could not copy automatically. Copy the credentials manually.');
    }
  }

  protected async loadCompanies(): Promise<void> {
    if (this.currentUserRole() !== 'Super Admin' || this.companyAdminLoading()) return;
    this.companyAdminLoading.set(true);
    this.companyAdminError.set('');
    try {
      await this.tenantContext.getCompanies();
    } catch (error) {
      this.companyAdminError.set(
        error instanceof Error ? error.message : 'Companies could not be loaded.',
      );
    } finally {
      this.companyAdminLoading.set(false);
    }
  }

  protected async createCompany(): Promise<void> {
    const name = this.newCompanyName().trim();
    const slug = this.newCompanySlug().trim().toLowerCase();
    if (!name || !slug || this.companyAdminLoading()) return;
    this.companyAdminLoading.set(true);
    this.companyAdminError.set('');
    try {
      await this.tenantContext.createCompany(name, slug);
      this.newCompanyName.set('');
      this.newCompanySlug.set('');
      this.showToast('Company created');
    } catch (error) {
      this.companyAdminError.set(
        error instanceof Error ? error.message : 'Company could not be created.',
      );
    } finally {
      this.companyAdminLoading.set(false);
    }
  }

  protected async enterCompany(company: CompanySummary): Promise<void> {
    if (company.status !== 'active' || company.id === this.tenantContext.current()?.companyId)
      return;
    this.companyAdminLoading.set(true);
    this.prospectsLoading.set(true);
    this.companyAdminError.set('');
    try {
      await this.leadPulse.stop();
      const context = await this.tenantContext.switchCompany(company.id);
      this.auth.user.update((user) => (user ? { ...user, modules: context.modules } : user));
      this.resetOverviewCache();
      this.resetNotificationView();
      this.workspaceUsers.set([]);
      this.selectedOwnerUserId.set('');
      await Promise.all([this.loadAuthorizedWorkspaceData(), this.leadPulse.start()]);
      this.showToast(`Entered ${company.name}`);
    } catch (error) {
      this.companyAdminError.set(
        error instanceof Error ? error.message : 'Company context could not be changed.',
      );
    } finally {
      this.companyAdminLoading.set(false);
    }
  }

  protected async switchCompany(companyId: string): Promise<void> {
    const company = this.tenantContext.availableCompanies().find((item) => item.id === companyId);
    if (!company || company.id === this.tenantContext.current()?.companyId) return;
    this.companyAdminLoading.set(true);
    this.prospectsLoading.set(true);
    try {
      await this.leadPulse.stop();
      const context = await this.tenantContext.switchCompany(company.id);
      this.auth.user.update((user) => (user ? { ...user, modules: context.modules } : user));
      this.resetOverviewCache();
      this.resetNotificationView();
      this.currentUserRole.set(
        context.isSuperAdmin
          ? 'Super Admin'
          : this.resolveUserRole(context.role ? [context.role] : []),
      );
      this.workspaceUsers.set([]);
      this.selectedOwnerUserId.set('');
      await Promise.all([this.loadAuthorizedWorkspaceData(), this.leadPulse.start()]);
      this.navigateTo(
        this.canAccessPage(this.activePage()) ? this.activePage() : this.firstAccessiblePage(),
      );
      this.showToast(`Now viewing ${company.name}`);
    } catch (error) {
      this.showToast(error instanceof Error ? error.message : 'Company could not be changed');
    } finally {
      this.companyAdminLoading.set(false);
    }
  }

  protected toggleCompanySwitcher(event: MouseEvent): void {
    event.stopPropagation();
    if (this.currentUserRole() !== 'Super Admin' || this.companyAdminLoading()) return;
    if (this.sidebarCollapsed()) this.sidebarCollapsed.set(false);
    this.companySwitcherOpen.update((open) => !open);
  }

  protected async switchCompanyFromSidebar(companyId: string): Promise<void> {
    if (this.currentUserRole() !== 'Super Admin' || this.companyAdminLoading()) return;
    const company = this.tenantContext.availableCompanies().find((item) => item.id === companyId);
    if (!company) {
      this.companySwitcherOpen.set(false);
      this.showToast('That company is no longer available');
      return;
    }
    if (company.id === this.tenantContext.current()?.companyId) {
      this.companySwitcherOpen.set(false);
      return;
    }

    this.companyAdminLoading.set(true);
    this.prospectsLoading.set(true);
    this.companySwitcherOpen.set(false);
    try {
      await this.tenantContext.switchCompany(company.id);
      this.reloadWorkspace();
    } catch (error) {
      this.showToast(error instanceof Error ? error.message : 'Company could not be changed');
      this.companyAdminLoading.set(false);
    }
  }

  protected reloadWorkspace(): void {
    window.location.reload();
  }

  protected filterByUser(ownerUserId: string): void {
    this.selectedOwnerUserId.set(ownerUserId);
    this.currentPage.set(1);
    this.prospectCurrentPage.set(1);
    this.activityLogCurrentPage.set(1);
    this.refreshRealtimeData();
    if (this.activePage() === 'overview') void this.loadOverview();
    if (this.activePage() === 'activity-logs') void this.loadActivityLogs();
  }

  protected async toggleCompanyStatus(company: CompanySummary): Promise<void> {
    const status = company.status === 'active' ? 'suspended' : 'active';
    if (company.id === this.tenantContext.current()?.companyId && status === 'suspended') {
      this.companyAdminError.set('Switch to another company before suspending this one.');
      return;
    }
    this.companyAdminLoading.set(true);
    this.companyAdminError.set('');
    try {
      await this.tenantContext.setCompanyStatus(company.id, status);
      this.showToast(status === 'active' ? 'Company activated' : 'Company suspended');
    } catch (error) {
      this.companyAdminError.set(
        error instanceof Error ? error.message : 'Company status could not be changed.',
      );
    } finally {
      this.companyAdminLoading.set(false);
    }
  }

  private roleCode(role: UserRole): string {
    const codes: Record<UserRole, string> = {
      'Super Admin': 'super_admin',
      Admin: 'company_admin',
      User: 'manager',
    };
    return codes[role];
  }

  private moduleCode(module: UserModule): string {
    const codes: Record<UserModule, string> = {
      'Live Feed': 'live_feed',
      Overview: 'overview',
      Prospects: 'prospects',
      Campaigns: 'campaigns',
      'Website Leads': 'website_leads',
      DND: 'dnd',
      Offers: 'offers',
      'Offer Approvals': 'offer_approvals',
      Inbox: 'inbox',
      'Prospect Finder': 'scraper',
      'Activity Logs': 'activity_logs',
      Settings: 'settings',
      'Settings: Agency Setup': 'settings_account',
      'Settings: User Management': 'settings_users',
      'Settings: Connected Mailboxes': 'settings_mailboxes',
      'Settings: Background Services': 'settings_background_services',
    };
    return codes[module];
  }

  private defaultModulesForRole(role: UserRole): UserModule[] {
    if (role === 'Super Admin' || role === 'Admin') {
      return [...this.availableUserModules, ...this.availableSettingsModules];
    }
    return ['Overview', 'Prospects', 'Campaigns', 'DND', 'Inbox', 'Prospect Finder'];
  }

  protected userCanReceiveModule(module: UserModule): boolean {
    return this.availableUserModules.includes(module) || this.availableSettingsModules.includes(module);
  }

  private validDailyProspectLimit(value: number | null): boolean {
    return value === null || (Number.isInteger(value) && value >= 1 && value <= 100000);
  }

  protected resetFilters(): void {
    this.liveOpenedFrom.set('');
    this.liveOpenedTo.set('');
    this.liveCreatedFrom.set('');
    this.liveCreatedTo.set('');
    this.appliedLiveDateFilters.set({
      openedFrom: '',
      openedTo: '',
      createdFrom: '',
      createdTo: '',
    });
    this.currentPage.set(1);
    this.filterOpen.set(false);
    void this.loadLiveFeed();
  }

  private isValidDateRange(from: string, to: string): boolean {
    return !from || !to || from <= to;
  }

  private pageNumberWindow(currentPage: number, totalPages: number): number[] {
    const firstPage = Math.floor((currentPage - 1) / 3) * 3 + 1;
    const visiblePageCount = Math.min(3, totalPages - firstPage + 1);
    return Array.from({ length: visiblePageCount }, (_, index) => firstPage + index);
  }

  protected goToPage(page: number): void {
    if (!this.liveFeedLoading() && page >= 1 && page <= this.totalPages()) {
      this.currentPage.set(page);
      void this.loadLiveFeed();
    }
  }

  protected refreshLiveFeed(): void {
    if (!this.liveFeedLoading()) void this.loadLiveFeed();
  }

  protected refreshProspects(): void {
    if (!this.prospectsLoading()) void this.loadProspects();
  }

  protected toggleProspectKpi(kpi: 'queued' | 'sent' | 'opened' | 'replied'): void {
    this.activeProspectKpi.update(current => current === kpi ? null : kpi);
    this.prospectCurrentPage.set(1);
    void this.loadProspects();
  }

  protected clearProspectKpi(): void {
    if (!this.activeProspectKpi()) return;
    this.activeProspectKpi.set(null);
    this.prospectCurrentPage.set(1);
    void this.loadProspects();
  }

  protected goToProspectPage(page: number): void {
    if (!this.prospectsLoading() && page >= 1 && page <= this.prospectTotalPages()) {
      this.prospectCurrentPage.set(page);
      void this.loadProspects();
    }
  }

  protected goToPreviousProspectPageGroup(): void {
    this.goToProspectPage(Math.max(1, this.prospectPageNumbers()[0] - 3));
  }

  protected goToNextProspectPageGroup(): void {
    this.goToProspectPage(
      Math.min(this.prospectTotalPages(), (this.prospectPageNumbers().at(-1) ?? 0) + 1),
    );
  }

  private handleProspectUpdated(event: LeadPulseEvent<ApiProspect>): void {
    const updated = this.mapProspect(event.record);
    this.prospectRows.update((rows) =>
      rows.map((row) => (row.id === event.recordId ? updated : row)),
    );
    this.selectedLead.update((lead) => (lead?.id === event.recordId ? updated : lead));
    this.clearOverviewCache();
    if (this.activePage() === 'overview') void this.loadOverview(true);
  }

  protected setProspectPageSize(pageSize: number): void {
    if (!this.prospectPageSizeOptions.includes(pageSize as 20 | 50 | 100)) return;
    this.prospectPageSize.set(pageSize);
    this.prospectCurrentPage.set(1);
    void this.loadProspects();
  }

  protected applyActivityLogFilters(): void {
    this.activityLogCurrentPage.set(1);
    void this.loadActivityLogs();
  }

  protected resetActivityLogFilters(): void {
    this.activityLogSource.set('All');
    this.activityLogEventType.set('All');
    this.activityLogSearch.set('');
    this.activityLogCurrentPage.set(1);
    void this.loadActivityLogs();
  }

  protected refreshActivityLogs(): void {
    if (!this.activityLogsLoading()) void this.loadActivityLogs();
  }

  protected goToActivityLogPage(page: number): void {
    if (!this.activityLogsLoading() && page >= 1 && page <= this.activityLogTotalPages()) {
      this.activityLogCurrentPage.set(page);
      void this.loadActivityLogs();
    }
  }

  protected goToPreviousActivityLogPageGroup(): void {
    this.goToActivityLogPage(Math.max(1, this.activityLogPageNumbers()[0] - 3));
  }

  protected goToNextActivityLogPageGroup(): void {
    this.goToActivityLogPage(
      Math.min(this.activityLogTotalPages(), (this.activityLogPageNumbers().at(-1) ?? 0) + 1),
    );
  }

  protected activityEventLabel(eventType: string): string {
    const labels: Record<string, string> = {
      prospect_created: 'Prospect created',
      prospect_status_changed: 'Status changed',
      live_feed_created: 'Live Feed created',
      live_feed_updated: 'Live Feed updated',
      scraper_run_started: 'Scraper started',
      scraper_run_completed: 'Scraper completed',
      scraper_run_failed: 'Scraper failed',
    };
    return labels[eventType] ?? eventType.replaceAll('_', ' ');
  }

  private async loadWorkspaceUsers(): Promise<void> {
    if (!this.auth.user() || this.currentUserRole() !== 'Super Admin') return;

    this.workspaceUsersLoading.set(true);
    this.workspaceUsersError.set('');
    try {
      const users = await this.workspaceUsersApi.getAll();
      this.workspaceUsers.set(users.map((user) => this.mapWorkspaceUser(user)));
    } catch {
      this.workspaceUsers.set([]);
      this.workspaceUsersError.set(
        'Users could not be loaded. Check that the updated backend is running.',
      );
    } finally {
      this.workspaceUsersLoading.set(false);
    }
  }

  private mapWorkspaceUser(user: ApiWorkspaceUser): WorkspaceUser {
    const role = this.resolveUserRole(user.roles);
    const moduleLabels: Record<string, UserModule> = {
      live_feed: 'Live Feed',
      overview: 'Overview',
      prospects: 'Prospects',
      campaigns: 'Campaigns',
      dnd: 'DND',
      offers: 'Offers',
      offer_approvals: 'Offer Approvals',
      scraper: 'Prospect Finder',
      activity_logs: 'Activity Logs',
      settings: 'Settings',
      settings_account: 'Settings: Agency Setup',
      settings_users: 'Settings: User Management',
      settings_mailboxes: 'Settings: Connected Mailboxes',
      settings_background_services: 'Settings: Background Services',
    };
    return {
      id: user.id,
      username: user.username,
      name: user.fullName,
      email: user.email,
      role,
      status: user.isLocked ? 'Locked' : user.isActive ? 'Active' : 'Suspended',
      dailyProspectLimit: user.dailyProspectLimit,
      modules: user.modules
        .map((module) => moduleLabels[module])
        .filter((module): module is UserModule => Boolean(module)),
    };
  }

  private async loadActivityLogs(): Promise<void> {
    if (!this.auth.user()) return;

    this.activityLogsLoading.set(true);
    this.activityLogsError.set('');
    try {
      const result = await this.activityLogsApi.getPage(
        this.activityLogCurrentPage(),
        this.activityLogPageSize,
        this.activityLogSource() === 'All' ? undefined : this.activityLogSource(),
        this.activityLogEventType() === 'All' ? undefined : this.activityLogEventType(),
        this.activityLogSearch().trim() || undefined,
        this.selectedOwnerUserId() || undefined,
      );
      this.activityLogRows.set(result.items);
      this.activityLogTotalCount.set(result.totalCount);
    } catch {
      this.activityLogsError.set('Activity logs could not be loaded.');
    } finally {
      this.activityLogsLoading.set(false);
    }
  }

  protected async loadOffers(): Promise<void> {
    if (!this.auth.user() || !this.hasModule('Prospects')) return;
    this.offersLoading.set(true);
    this.offersError.set('');
    try {
      this.offers.set(await this.offersApi.getAll());
    } catch {
      this.offers.set([]);
      this.offersError.set(
        'Offers could not be loaded. Run the offers database migration and restart the backend.',
      );
    } finally {
      this.offersLoading.set(false);
    }
  }

  protected setOffersTab(tab: OffersTab): void {
    if (tab === 'pending-approvals' && !this.hasModule('Offer Approvals')) return;
    this.offersTab.set(tab);
    this.updateWorkspaceLocation({ offers: tab === 'library' ? null : tab });
    this.offerMenuId.set(null);
    if (tab === 'pending-approvals') void this.loadPendingOffers();
  }

  protected moveOffersTab(event: Event, tab: OffersTab): void {
    event.preventDefault();
    this.setOffersTab(tab);
    queueMicrotask(() =>
      document
        .getElementById(tab === 'library' ? 'offers-library-tab' : 'offers-approvals-tab')
        ?.focus(),
    );
  }

  protected async loadPendingOffers(): Promise<void> {
    if (!this.auth.user() || !this.hasModule('Offer Approvals')) return;
    this.pendingOffersLoading.set(true);
    this.pendingOffersError.set('');
    try {
      this.pendingOffers.set(await this.offersApi.getPendingApprovals());
    } catch {
      this.pendingOffers.set([]);
      this.pendingOffersError.set('Pending approvals could not be loaded.');
      this.showToast('Pending approvals could not be loaded');
    } finally {
      this.pendingOffersLoading.set(false);
    }
  }

  protected openOfferReview(offer: Offer, decision: 'approve' | 'reject'): void {
    this.reviewOffer.set(offer);
    this.reviewDecision.set(decision);
    this.reviewReason.set('');
  }

  protected closeOfferReview(): void {
    if (!this.reviewSaving()) this.reviewOffer.set(null);
  }

  protected async submitOfferReview(): Promise<void> {
    const offer = this.reviewOffer();
    const reason = this.reviewReason().trim();
    if (!offer || !reason || this.reviewSaving()) {
      if (!reason) this.showToast('A compliance reason is required');
      return;
    }
    this.reviewSaving.set(true);
    try {
      const approved = this.reviewDecision() === 'approve';
      const updated = await this.offersApi.review(offer.id, approved, reason);
      this.pendingOffers.update((items) => items.filter((item) => item.id !== offer.id));
      this.offers.update((items) => items.map((item) => (item.id === updated.id ? updated : item)));
      this.reviewOffer.set(null);
      this.showToast(`${offer.name} ${approved ? 'approved' : 'rejected'}`);
    } catch {
      this.showToast('The compliance decision could not be saved');
    } finally {
      this.reviewSaving.set(false);
    }
  }

  protected async openOfferComposer(): Promise<void> {
    if (!this.offers().length) await this.loadOffers();
    const offer = this.offers().find((item) => item.isActive) ?? this.offers()[0];
    this.editingOfferId.set(offer?.id ?? null);
    this.offerName.set(offer?.name ?? '');
    this.offerSubject.set(offer?.emailSubject ?? 'A smarter way to manage your energy costs');
    this.offerBody.set(
      offer?.emailBody ?? 'Hi {{name}},\n\nWe would love to help you explore your energy options.',
    );
    this.offersError.set('');
    this.offerComposerOpen.set(true);
  }

  protected beginNewOfferTemplate(): void {
    if (this.offerSaving()) return;
    this.editingOfferId.set(null);
    this.offerName.set('');
    this.offerSubject.set('');
    this.offerBody.set('');
    this.offersError.set('');
  }

  protected async selectOfferTemplate(value: string): Promise<void> {
    const offer = this.offers().find((item) => item.id === Number(value));
    if (!offer || this.offerSaving()) return;
    this.editOffer(offer);
    if (offer.isActive) return;
    this.offerSaving.set(true);
    try {
      const active = await this.offersApi.setActive(offer.id, true);
      this.offers.update((items) =>
        items.map((item) => ({ ...item, isActive: item.id === active.id })),
      );
      this.showToast(`Using “${active.name}” for future emails`);
    } catch {
      this.offersError.set('This template could not be activated. Please try again.');
    } finally {
      this.offerSaving.set(false);
    }
  }

  protected closeOfferComposer(): void {
    if (!this.offerSaving()) {
      this.offerComposerOpen.set(false);
      this.editingOfferId.set(null);
    }
  }

  protected editOffer(offer: Offer): void {
    this.editingOfferId.set(offer.id);
    this.offerName.set(offer.name);
    this.offerSubject.set(offer.emailSubject);
    this.offerBody.set(offer.emailBody);
    this.offersError.set('');
    this.offerMenuId.set(null);
    this.offerComposerOpen.set(true);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  protected toggleOfferMenu(id: number): void {
    this.offerMenuId.update((current) => (current === id ? null : id));
  }

  protected async createOffer(): Promise<void> {
    const name = this.offerName().trim();
    const subject = this.offerSubject().trim();
    const body = this.offerBody();
    if (!name || !subject || !body.trim()) {
      this.offersError.set('Offer name, email subject, and email body are required.');
      return;
    }
    this.offerSaving.set(true);
    this.offersError.set('');
    try {
      const editingId = this.editingOfferId();
      const offer =
        editingId === null
          ? await this.offersApi.create(name, subject, body)
          : await this.offersApi.update(editingId, name, subject, body);
      this.offers.update((items) =>
        editingId === null
          ? [offer, ...items.map((item) => ({ ...item, isActive: false }))]
          : items.map((item) => (item.id === offer.id ? offer : item)),
      );
      this.editingOfferId.set(offer.id);
      this.offerName.set(offer.name);
      this.showToast(editingId === null ? 'Template created and selected' : 'Template changes saved');
    } catch {
      this.offersError.set('The offer could not be created. Please try again.');
    } finally {
      this.offerSaving.set(false);
    }
  }

  protected async toggleOffer(offer: Offer): Promise<void> {
    if (offer.approvalStatus !== 'Approved') {
      this.showToast('Only approved offers can be activated');
      return;
    }
    if (this.togglingOfferId() !== null) return;
    this.togglingOfferId.set(offer.id);
    try {
      const updated = await this.offersApi.setActive(offer.id, !offer.isActive);
      this.offers.update((items) =>
        items.map((item) =>
          item.id === updated.id ? updated : updated.isActive ? { ...item, isActive: false } : item,
        ),
      );
      this.showToast(`${updated.name} is now ${updated.isActive ? 'active' : 'inactive'}`);
    } catch {
      this.showToast('Offer status could not be updated');
    } finally {
      this.togglingOfferId.set(null);
    }
  }

  protected requestDeleteOffer(offer: Offer): void {
    this.offerMenuId.set(null);
    this.deleteOfferCandidate.set(offer);
  }

  protected closeDeleteOfferDialog(): void {
    if (this.deletingOfferId() === null) this.deleteOfferCandidate.set(null);
  }

  protected async deleteOffer(): Promise<void> {
    const offer = this.deleteOfferCandidate();
    if (!offer || this.deletingOfferId() !== null) return;
    this.deletingOfferId.set(offer.id);
    try {
      await this.offersApi.delete(offer.id);
      this.offers.update((items) => items.filter((item) => item.id !== offer.id));
      if (this.editingOfferId() === offer.id) this.closeOfferComposer();
      this.deleteOfferCandidate.set(null);
      this.showToast(`Offer “${offer.name}” deleted`);
    } catch {
      this.showToast('Offer could not be deleted');
    } finally {
      this.deletingOfferId.set(null);
    }
  }

  protected async loadDndEmails(): Promise<void> {
    if (!this.auth.user()) return;
    this.dndEmailsLoading.set(true);
    this.dndEmailsError.set('');
    try {
      this.dndEmails.set(await this.dndEmailsApi.getAll());
    } catch {
      this.dndEmails.set([]);
      this.dndEmailsError.set('DND emails could not be loaded.');
      this.showToast('DND emails could not be loaded');
    } finally {
      this.dndEmailsLoading.set(false);
    }
  }

  private async loadProspects(): Promise<void> {
    if (!this.auth.user()) return;

    const requestSequence = ++this.prospectLoadSequence;
    this.prospectsLoading.set(true);
    this.prospectsError.set('');
    try {
      const result = await this.prospectsApi.getPage(
        this.prospectCurrentPage(),
        this.prospectPageSize(),
        this.currentProspectFilters(),
      );
      if (requestSequence === this.prospectLoadSequence) {
        this.prospectRows.set(result.items.map((item) => this.mapProspect(item)));
        this.prospectCustomFieldColumns.set(result.customFieldColumns ?? []);
        this.prospectTotalCount.set(result.totalCount);
        this.prospectAvailableTotalCount.set(result.availableTotalCount);
        this.prospectFollowUpNeededCount.set(result.followUpNeededCount);
        this.prospectNoResponseCount.set(result.noResponseCount);
        this.prospectEngagedOpenedCount.set(result.engagedOpenedCount);
        this.prospectRepliesToHandleCount.set(result.repliesToHandleCount);
      }
    } catch {
      if (requestSequence === this.prospectLoadSequence) {
        this.prospectRows.set([]);
        this.prospectCustomFieldColumns.set([]);
        this.prospectTotalCount.set(0);
        this.prospectAvailableTotalCount.set(0);
        this.prospectsError.set(
          'Prospects could not be loaded. Check that the backend is running.',
        );
      }
    } finally {
      if (requestSequence === this.prospectLoadSequence) this.prospectsLoading.set(false);
    }
  }

  private async loadLiveFeed(): Promise<void> {
    if (!this.auth.user()) return;

    const requestSequence = ++this.liveFeedLoadSequence;
    this.liveFeedLoading.set(true);
    this.liveFeedError.set('');
    try {
      const filters = this.appliedLiveDateFilters();
      const result = await this.liveFeedApi.getPage(this.currentPage(), this.pageSize, {
        openedFrom: filters.openedFrom || undefined,
        openedTo: filters.openedTo || undefined,
        createdFrom: filters.createdFrom || undefined,
        createdTo: filters.createdTo || undefined,
        searchField: this.liveSearchField(),
        search: this.liveSearchTerm().trim() || undefined,
        ownerUserId: this.selectedOwnerUserId() || undefined,
      });
      if (requestSequence === this.liveFeedLoadSequence) {
        this.liveFeedRows.set(result.items.map((item) => this.mapLiveFeedRecord(item)));
        this.liveFeedTotalCount.set(result.totalCount);
      }
    } catch {
      if (requestSequence === this.liveFeedLoadSequence) {
        this.liveFeedRows.set([]);
        this.liveFeedTotalCount.set(0);
        this.liveFeedError.set('Live Feed could not be loaded. Check that the backend is running.');
      }
    } finally {
      if (requestSequence === this.liveFeedLoadSequence) this.liveFeedLoading.set(false);
    }
  }

  private mapLiveFeedRecord(record: ApiLiveFeedRecord): LeadFeedRow {
    return {
      id: record.id,
      displayId: record.displayId,
      name: record.name,
      type: record.type,
      phone: record.phone ?? '',
      email: record.email ?? '',
      address: record.address ?? '',
      zipcode: record.zipcode ?? '',
      status: record.status,
      openedAt: this.formatDateTime(record.openedAt),
      createdAt: this.formatDateTime(record.createdAt),
      emailSubject: record.emailSubject ?? '',
      emailPreview: record.emailBody ?? '',
    };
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
      website: prospect.website ?? '',
      zipcode: prospect.zipcode ?? '',
      status: prospect.status,
      openedAt: '',
      createdAt: this.formatDateTime(prospect.createdAt),
      updatedAt: this.formatDateTime(prospect.updatedAt),
      customFields: prospect.customFields ?? {},
      emailSubject: prospect.emailSubject ?? '',
      emailPreview: prospect.emailBody ?? '',
    };
  }

  protected formatDateTime(value: string): string {
    const timeZone = localStorage.getItem('pulse.display-timezone') || 'America/New_York';
    return new Intl.DateTimeFormat('en-US', {
      timeZone,
      month: 'short',
      day: '2-digit',
      year: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      timeZoneName: 'short',
    }).format(new Date(value));
  }

  protected showTableTooltip(event: MouseEvent): void {
    const cell = (event.target as HTMLElement).closest<HTMLElement>('td[data-tooltip]');
    const text = cell?.dataset['tooltip']?.trim();
    if (!cell || !text) return;

    const bounds = cell.getBoundingClientRect();
    const tooltipWidth = Math.min(320, Math.max(48, text.length * 6 + 20));
    const x = Math.max(
      tooltipWidth / 2 + 8,
      Math.min(bounds.left + bounds.width / 2, window.innerWidth - tooltipWidth / 2 - 8),
    );
    this.tableTooltip.set({ text, x, y: bounds.bottom + 6 });
  }

  protected hideTableTooltip(): void {
    this.tableTooltip.set(null);
  }

  protected exportLiveFeed(): void {
    const rows = this.filteredActivities().map((lead) => {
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

  protected async exportProspects(): Promise<void> {
    if (this.prospectsExporting()) return;
    this.prospectsExporting.set(true);
    try {
      const filters = this.currentProspectFilters();
      const prospects: ApiProspect[] = [];
      let page = 1;
      let totalCount = 0;
      do {
        const result = await this.prospectsApi.getPage(page, 1000, filters);
        prospects.push(...result.items);
        totalCount = result.totalCount;
        if (!result.items.length) break;
        page += 1;
      } while (prospects.length < totalCount);

      if (!prospects.length) {
        this.showToast('No prospects match the selected export');
        return;
      }

      const kpi = this.activeProspectKpi();
      const scopeLabel = kpi ? `${this.prospectKpiLabel(kpi)} Prospects` : 'All Prospects';
      const theme = this.agencyThemeOptions.find((option) => option.value === this.agencyTheme())
        ?? this.agencyThemeOptions[0];
      const rows = prospects.map((item) => this.mapProspect(item)).map((prospect) => [
        prospect.name,
        prospect.type,
        prospect.phone,
        prospect.email,
        prospect.website,
        prospect.address,
        prospect.zipcode,
        prospect.status,
        prospect.createdAt,
        prospect.updatedAt,
      ]);

      await this.downloadProspectsExcel(
        `Pulse-${kpi ?? 'all'}-prospects.xlsx`,
        ['Name', 'Type', 'Phone #', 'Email', 'Website', 'Address', 'ZipCode', 'Status', 'Created Date', 'Updated Date'],
        rows,
        scopeLabel,
        {
          title: `${this.agencyName() || 'Pulse'} — ${scopeLabel}`,
          subtitle: `${rows.length} records · Exported ${this.formatDateTime(new Date().toISOString())}`,
          colors: theme.colors,
        },
      );
      this.showToast(`${rows.length} prospect records exported to Excel`);
    } catch {
      this.showToast('Prospects could not be exported. Please try again.');
    } finally {
      this.prospectsExporting.set(false);
    }
  }

  private currentProspectFilters(): ProspectDateFilters {
    const bounds = this.overviewDateBounds();
    return {
      createdFrom: bounds.fromKey,
      createdTo: bounds.toKey,
      searchField: this.prospectSearchField(),
      search: this.prospectSearchTerm().trim() || undefined,
      kpi: this.activeProspectKpi() ?? undefined,
      ownerUserId: this.selectedOwnerUserId() || undefined,
    };
  }

  protected prospectKpiLabel(kpi: 'queued' | 'sent' | 'opened' | 'replied'): string {
    return kpi === 'queued' ? 'Queued' : kpi === 'sent' ? 'Emails Sent' : kpi === 'opened' ? 'Opened' : 'Replied';
  }

  protected exportActivityLogs(): void {
    const rows = this.activityLogRows().map((activity) => [
      this.formatDateTime(activity.createdAt),
      this.activityEventLabel(activity.eventType),
      activity.source,
      activity.prospectDisplayId ?? '',
      activity.prospectName ?? '',
      activity.oldStatus ?? '',
      activity.newStatus ?? '',
      activity.message,
      activity.actor,
    ]);

    this.downloadExcel(
      'energy-center-activity-logs.xls',
      [
        'Date & Time',
        'Event',
        'Source',
        'Lead ID',
        'Lead Name',
        'Old Status',
        'New Status',
        'Details',
        'Actor',
      ],
      rows,
      'Activity Logs',
    );
    this.showToast(`${rows.length} activity log records exported to Excel`);
  }

  protected openEmailDetails(lead: LeadFeedRow | ProspectRow): void {
    this.hideTableTooltip();
    this.selectedLead.set(lead);
    this.emailEditMode.set(false);
    this.resetEmailDraft(lead);
  }

  protected async sendProspect(prospect: ProspectRow): Promise<void> {
    if (prospect.status !== 'Queued' || this.sendingProspectId() !== null) return;
    if (!prospect.email) {
      this.showToast('This prospect does not have an email address');
      return;
    }
    this.sendingProspectId.set(prospect.id);
    try {
      const updated = await this.prospectsApi.sendEmail(prospect.id);
      this.handleProspectUpdated({
        eventId: `local:${updated.id}:${updated.updatedAt}`,
        eventType: 'ProspectUpdated',
        occurredAt: updated.updatedAt,
        recordId: updated.id,
        record: updated,
      });
      this.showToast(`Email sent to ${prospect.email}`);
    } catch (error) {
      this.showToast(error instanceof Error ? error.message : 'The email could not be sent');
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

  protected async saveEditedEmail(): Promise<void> {
    const lead = this.selectedLead();
    const email = this.emailDraftRecipient().trim();
    const emailSubject = this.emailDraftSubject().trim();
    const emailPreview = this.emailDraftBody().trim();

    if (!lead || !email || !emailSubject || !emailPreview) {
      this.showToast('Recipient, subject, and email body are required');
      return;
    }

    const update: EmailDraft = { email, emailSubject, emailPreview };
    try {
      await this.prospectsApi.updateEmailContent(lead.id, emailSubject, emailPreview);
      this.prospectEmailOverrides.update((overrides) => ({ ...overrides, [lead.id]: update }));
      this.selectedLead.set({ ...lead, ...update });
      this.prospectRows.update((rows) =>
        rows.map((row) => (row.id === lead.id ? { ...row, ...update } : row)),
      );
      this.emailEditMode.set(false);
      this.showToast('Prospect email saved');
    } catch {
      this.showToast('The prospect email could not be saved');
    }
  }

  protected async sendProspectEmail(): Promise<void> {
    const lead = this.selectedLead();
    if (!lead || this.activePage() !== 'prospects' || this.sendingProspectId() !== null) return;
    await this.sendProspect(lead as ProspectRow);
    if (this.selectedLead()?.status === 'Email Sent') this.closeEmailDetails();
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

  private downloadExcel(
    filename: string,
    headers: string[],
    rows: Array<Array<string | number>>,
    sheetName: string,
  ): void {
    const escapeCell = (value: string | number) => {
      const text = String(value);
      const spreadsheetSafe = /^[=+\-@]/.test(text) ? `'${text}` : text;
      return spreadsheetSafe
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    };
    const headerHtml = headers.map((header) => `<th>${escapeCell(header)}</th>`).join('');
    const rowsHtml = rows
      .map((row) => `<tr>${row.map((value) => `<td>${escapeCell(value)}</td>`).join('')}</tr>`)
      .join('');
    const workbook = `<!doctype html><html xmlns:x="urn:schemas-microsoft-com:office:excel"><head><meta charset="utf-8"><meta name="ProgId" content="Excel.Sheet"><title>${escapeCell(sheetName)}</title></head><body><table><thead><tr>${headerHtml}</tr></thead><tbody>${rowsHtml}</tbody></table></body></html>`;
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

  private async downloadProspectsExcel(
    filename: string,
    headers: string[],
    rows: Array<Array<string | number>>,
    sheetName: string,
    style: { title: string; subtitle: string; colors: string[] },
  ): Promise<void> {
    const excelJs = await import('exceljs');
    const workbook = new (excelJs as unknown as { default: typeof excelJs }).default.Workbook();
    workbook.creator = 'Pulse';
    workbook.created = new Date();

    const worksheet = workbook.addWorksheet(sheetName.slice(0, 31), {
      views: [{ state: 'frozen', ySplit: 3 }],
    });
    const toArgb = (color: string) => `FF${color.replace('#', '').toUpperCase()}`;
    const [dark, accent, highlight] = style.colors.map(toArgb);
    const borderColor = 'FFD8E0DA';
    const safeValue = (value: string | number) => {
      const text = String(value ?? '');
      return /^[=+\-@]/.test(text) ? `'${text}` : text;
    };

    worksheet.mergeCells(1, 1, 1, headers.length);
    const titleCell = worksheet.getCell(1, 1);
    titleCell.value = style.title;
    titleCell.font = { name: 'Arial', size: 18, bold: true, color: { argb: 'FFFFFFFF' } };
    titleCell.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: dark } };
    titleCell.alignment = { vertical: 'middle', horizontal: 'left' };
    worksheet.getRow(1).height = 32;

    worksheet.mergeCells(2, 1, 2, headers.length);
    const subtitleCell = worksheet.getCell(2, 1);
    subtitleCell.value = style.subtitle;
    subtitleCell.font = { name: 'Arial', size: 10, color: { argb: dark } };
    subtitleCell.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: highlight } };
    subtitleCell.alignment = { vertical: 'middle', horizontal: 'left' };
    worksheet.getRow(2).height = 22;

    const headerRow = worksheet.addRow(headers);
    headerRow.height = 24;
    headerRow.eachCell((cell) => {
      cell.font = { name: 'Arial', size: 10, bold: true, color: { argb: 'FFFFFFFF' } };
      cell.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: accent } };
      cell.alignment = { vertical: 'middle', horizontal: 'left' };
      cell.border = { bottom: { style: 'thin', color: { argb: dark } } };
    });

    rows.forEach((row, index) => {
      const excelRow = worksheet.addRow(row.map(safeValue));
      excelRow.height = 20;
      excelRow.eachCell((cell) => {
        cell.font = { name: 'Arial', size: 10, color: { argb: 'FF17231D' } };
        cell.alignment = { vertical: 'middle', horizontal: 'left' };
        cell.border = { bottom: { style: 'hair', color: { argb: borderColor } } };
        if (index % 2 === 1) {
          cell.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FFF4F7F5' } };
        }
      });
    });

    const widths = [34, 24, 18, 34, 36, 42, 12, 18, 22, 22];
    worksheet.columns.forEach((column, index) => {
      column.width = widths[index] ?? 20;
    });
    worksheet.autoFilter = { from: { row: 3, column: 1 }, to: { row: 3, column: headers.length } };

    const buffer = await workbook.xlsx.writeBuffer();
    const blob = new Blob([new Uint8Array(buffer)], {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  }

  protected showToast(message: string, kind: 'success' | 'error' = 'success'): void {
    this.toastKind.set(kind);
    this.toast.set(message);
    window.setTimeout(() => this.toast.set(''), 2600);
  }
}
