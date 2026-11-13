import { Injectable, NgZone, signal } from '@angular/core';
import {
  HubConnection,
  HubConnectionBuilder,
  HubConnectionState,
  LogLevel,
} from '@microsoft/signalr';
import { Subject } from 'rxjs';
import { API_BASE_URL } from './api.config';
import { AuthService } from './auth.service';
import { ApiLiveFeedRecord } from './live-feed.service';
import { ApiProspect } from './prospects.service';
import { AppNotification } from './notifications.service';
import { TenantContextService } from './tenant-context.service';

export interface LeadPulseEvent<TRecord> {
  eventId: string;
  eventType: string;
  occurredAt: string;
  recordId: number;
  record: TRecord;
  jobId?: string | null;
}

export interface LeadSearchJobProgressEvent {
  eventId: string;
  eventType: 'LeadSearchJobProgress';
  occurredAt: string;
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
}

export type LeadPulseConnectionState =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'reconnecting';

@Injectable({ providedIn: 'root' })
export class LeadPulseService {
  private readonly hubUrl = `${API_BASE_URL.replace(/\/api$/, '')}/hubs/leads`;
  private readonly prospectCreatedSubject = new Subject<LeadPulseEvent<ApiProspect>>();
  private readonly prospectUpdatedSubject = new Subject<LeadPulseEvent<ApiProspect>>();
  private readonly notificationCreatedSubject = new Subject<LeadPulseEvent<AppNotification>>();
  private readonly liveFeedChangedSubject = new Subject<LeadPulseEvent<ApiLiveFeedRecord>>();
  private readonly connectedSubject = new Subject<void>();
  private readonly jobProgressSubject = new Subject<LeadSearchJobProgressEvent>();
  private readonly inboxChangedSubject = new Subject<{ eventId:string; mailboxId:string }>();
  private readonly seenEventIds = new Set<string>();
  private readonly seenProspectIds = new Set<number>();
  private readonly seenEventQueue: string[] = [];
  private readonly seenProspectQueue: number[] = [];
  private connection: HubConnection | null = null;
  private connectPromise: Promise<void> | null = null;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private shouldRun = false;

  readonly connectionState = signal<LeadPulseConnectionState>('disconnected');
  readonly prospectCreated$ = this.prospectCreatedSubject.asObservable();
  readonly prospectUpdated$ = this.prospectUpdatedSubject.asObservable();
  readonly notificationCreated$ = this.notificationCreatedSubject.asObservable();
  readonly liveFeedChanged$ = this.liveFeedChangedSubject.asObservable();
  readonly connected$ = this.connectedSubject.asObservable();
  readonly jobProgress$ = this.jobProgressSubject.asObservable();
  readonly inboxChanged$ = this.inboxChangedSubject.asObservable();

  constructor(
    private readonly auth: AuthService,
    private readonly ngZone?: NgZone,
  ) {}

  async start(): Promise<void> {
    this.shouldRun = true;
    if (!this.connection) this.connection = this.createConnection();
    await this.connect();
  }

  async stop(): Promise<void> {
    this.shouldRun = false;
    if (this.retryTimer) clearTimeout(this.retryTimer);
    this.retryTimer = null;
    this.connectPromise = null;
    this.seenEventIds.clear();
    this.seenProspectIds.clear();
    this.seenEventQueue.length = 0;
    this.seenProspectQueue.length = 0;
    if (this.connection) await this.connection.stop();
    this.connection = null;
    this.connectionState.set('disconnected');
  }

  private createConnection(): HubConnection {
    const companyId = sessionStorage.getItem(TenantContextService.storageKey);
    const hubUrl = companyId
      ? `${this.hubUrl}?company_id=${encodeURIComponent(companyId)}`
      : this.hubUrl;
    const connection = new HubConnectionBuilder()
      .withUrl(hubUrl, {
        accessTokenFactory: () => this.auth.accessToken ?? '',
      })
      .withAutomaticReconnect([0, 2000, 5000, 10000, 30000])
      .configureLogging(LogLevel.Warning)
      .build();

    connection.on('ProspectCreated', (message: LeadPulseEvent<ApiProspect>) => {
      if (!this.acceptProspectEvent(message)) return;
      this.runInAngular(() => this.prospectCreatedSubject.next(message));
    });
    connection.on('InboxChanged',(message:{eventId:string;mailboxId:string})=>{
      if(!this.acceptEvent(message.eventId))return;
      this.runInAngular(()=>this.inboxChangedSubject.next(message));
    });
    connection.on('ProspectUpdated', (message: LeadPulseEvent<ApiProspect>) => {
      if (!this.acceptEvent(message.eventId)) return;
      this.runInAngular(() => this.prospectUpdatedSubject.next(message));
    });
    connection.on('NotificationCreated', (message: LeadPulseEvent<AppNotification>) => {
      if (!this.acceptEvent(message.eventId)) return;
      this.runInAngular(() => this.notificationCreatedSubject.next(message));
    });
    connection.on('LiveFeedRecordCreated', (message: LeadPulseEvent<ApiLiveFeedRecord>) => {
      if (!this.acceptEvent(message.eventId)) return;
      this.runInAngular(() => this.liveFeedChangedSubject.next(message));
    });
    connection.on('LiveFeedRecordUpdated', (message: LeadPulseEvent<ApiLiveFeedRecord>) => {
      if (!this.acceptEvent(message.eventId)) return;
      this.runInAngular(() => this.liveFeedChangedSubject.next(message));
    });
    connection.on('LeadSearchJobProgress', (message: LeadSearchJobProgressEvent) =>
      this.runInAngular(() => this.handleJobProgress(message)));
    connection.onreconnecting(() => this.connectionState.set('reconnecting'));
    connection.onreconnected(() => {
      this.connectionState.set('connected');
      this.runInAngular(() => this.connectedSubject.next());
    });
    connection.onclose(() => {
      this.connectionState.set('disconnected');
      if (this.shouldRun) this.scheduleRetry();
    });
    return connection;
  }

  private async connect(): Promise<void> {
    if (!this.shouldRun || !this.auth.accessToken || !this.connection) return;
    if (this.connection.state !== HubConnectionState.Disconnected) return;
    if (this.connectPromise) return this.connectPromise;

    this.connectionState.set('connecting');
    this.connectPromise = this.connection
      .start()
      .then(() => {
        this.connectionState.set('connected');
        this.runInAngular(() => this.connectedSubject.next());
      })
      .catch(() => {
        this.connectionState.set('disconnected');
        if (this.shouldRun) this.scheduleRetry();
      })
      .finally(() => {
        this.connectPromise = null;
      });
    return this.connectPromise;
  }

  private scheduleRetry(): void {
    if (this.retryTimer || !this.shouldRun) return;
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      void this.connect();
    }, 5000);
  }

  private runInAngular(action: () => void): void {
    if (this.ngZone) this.ngZone.run(action);
    else action();
  }

  private acceptProspectEvent(message: LeadPulseEvent<ApiProspect>): boolean {
    if (!this.acceptEvent(message.eventId) || this.seenProspectIds.has(message.recordId)) {
      return false;
    }
    this.remember(this.seenProspectIds, this.seenProspectQueue, message.recordId);
    return true;
  }

  private handleJobProgress(message: LeadSearchJobProgressEvent): void {
    if (!message?.jobId || !this.acceptEvent(message.eventId)) return;
    this.jobProgressSubject.next(message);
  }

  private acceptEvent(eventId: string): boolean {
    if (!eventId || this.seenEventIds.has(eventId)) return false;
    this.remember(this.seenEventIds, this.seenEventQueue, eventId);
    return true;
  }

  private remember<T>(values: Set<T>, order: T[], value: T): void {
    values.add(value);
    order.push(value);
    if (order.length <= 1000) return;
    const oldest = order.shift();
    if (oldest !== undefined) values.delete(oldest);
  }
}
