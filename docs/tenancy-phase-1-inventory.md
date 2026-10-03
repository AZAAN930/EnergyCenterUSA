# Tenancy Phase 1 Inventory

Status: Complete  
Scope: `ECUSA` SQL Server database, ASP.NET backend, Python lead engine, Angular frontend  
Purpose: Establish the authoritative tenancy classification and authorization contract before any schema or runtime changes.

## 1. Agreed tenancy model

```text
Platform
└── Super Admin
    └── Company (tenant)
        ├── Company Admin
        └── Company User
```

The platform identity and the company membership are separate concepts:

- A user is a platform-global login identity.
- A membership connects a user to a company and supplies the company role, status, permissions, and quotas.
- `super_admin` is a platform role. It is not an ordinary company membership role.
- A request has one verified active-company context.
- Super Admin cross-company access must use an explicit, audited company context.
- Company Admin can operate on company resources and filter them by user.
- Company User can operate only on permitted modules and records they own or are assigned.

### Classification meanings

| Classification | Meaning |
|---|---|
| Platform-global | Shared platform identity, authorization catalog, infrastructure configuration, or migration metadata. Never implicitly copied into a company. |
| Company-owned | Belongs to exactly one company but is normally shared among authorized members of that company. |
| User-owned within a company | Belongs to exactly one company and one owning/assigned user. Company Admin can access it; ordinary users cannot access another user's record. |

## 2. Current database inventory

The live `ECUSA` database contains 19 user tables. None currently has a `company_id` column.

### `auth` schema

| Current table | Target classification | Current ownership signal | Required tenancy treatment |
|---|---|---|---|
| `auth.users` | Platform-global | User `id`; globally unique email and username | Keep login identity global. Do not add company role directly to this table. Company access moves to memberships. |
| `auth.roles` | Platform-global | Global role code | Keep role/permission templates global. Reserve `super_admin` as a platform role; company roles are assigned through memberships. |
| `auth.modules` | Platform-global | Global module code | Keep as the global feature/module catalog. |
| `auth.user_roles` | Platform-global, narrowed | Global user-to-role assignment | Retain only platform-level assignments such as `super_admin`. Migrate `admin`, `manager`, `agent`, and `viewer` into company memberships. |
| `auth.user_modules` | Company-owned assignment | User/module only | Replace or extend with membership/company-scoped module permissions. The current table cannot represent different access in different companies. |

New Phase 2 tables required:

| New table | Classification | Purpose |
|---|---|---|
| `auth.companies` | Platform-global registry | Tenant identity, lifecycle status, slug/name, timestamps. Each row represents a company boundary. |
| `auth.company_memberships` | Company-owned assignment | `company_id + user_id + company_role + status`, assignment audit, and company/user quotas. |
| `auth.permissions` | Platform-global | Stable action catalog. |
| `auth.role_permissions` | Platform-global template | Default permissions for each company-role template. |
| `auth.membership_modules` | Company-owned assignment | Optional per-membership module overrides if role permissions alone are insufficient. |

### `app_config` schema

| Current table | Target classification | Current ownership signal | Required tenancy treatment |
|---|---|---|---|
| `app_config.background_services` | Company-owned | Global service code only | Add `company_id`; key becomes company + service code. Webhook reads, updates, dispatches, secrets, and audit fields must use verified company context. |
| `app_config.lead_chat_resource_owners` | User-owned within a company | `owner_user_id` | Add `company_id`. Enforce company + resource type + resource ID. Retain user ownership as defense in depth. |
| `app_config.scraper_configuration` | Platform-global initially | Singleton row `id=1` | Keep provider routing and platform-owned API credentials global initially. Only Super Admin may read/update. Introduce a separate company configuration later only if per-company provider selection or BYOK is required. |

### `lead_management` schema

| Current table | Target classification | Current ownership signal | Required tenancy treatment |
|---|---|---|---|
| `lead_management.prospects` | User-owned within a company | Optional `source_job_id`; no user | Add `company_id`, `owner_user_id`, `created_by_user_id`. Scope all reads/writes, duplicates, idempotency, indexes, triggers, and exports. |
| `lead_management.live_feed` | User-owned within a company | Reuses prospect numeric ID | Add `company_id`, `owner_user_id`; enforce consistency with the source prospect. Do not rely on numeric ID alone. |
| `lead_management.offers` | Company-owned | `created_by` is display text | Add `company_id`, `created_by_user_id`, reviewer user ID. Offers are a company library; ordinary user mutation depends on permission, not ownership. |
| `lead_management.unsubscribe_emails` | Company-owned | Optional prospect link; email is globally unique while active | Add `company_id`; scope suppression checks and active-email uniqueness to company. The public unsubscribe flow must resolve a signed company/campaign context instead of searching every company by email. |
| `lead_management.activity_logs` | User-owned within a company | Actor is display text; optional prospect | Add `company_id`, `actor_user_id`, and optional `subject_user_id`. Ordinary users see events concerning their permitted records; Company Admin sees company logs. |
| `lead_management.realtime_events` | Company-owned | Record ID and event type only | Add `company_id` and, where applicable, `owner_user_id`. The listener must publish to company/user groups rather than global module groups. |

### `lead_scraper` schema

| Current table | Target classification | Current ownership signal | Required tenancy treatment |
|---|---|---|---|
| `lead_scraper.jobs` | User-owned within a company | `owner_user_id` | Add `company_id`; tenant-scope correlation IDs, quotas, claims, recovery, cancellation, progress, retries, metrics, and delivery. |
| `lead_scraper.candidates` | User-owned within a company | Inherits ownership only through `job_id` | Add `company_id` and retain `job_id`; direct worker queries must require or derive company scope. A redundant tenant key is justified for enforceable isolation and indexing. |
| `lead_scraper.conversations` | User-owned within a company | `owner_user_id` | Add `company_id`; all message, recent-list, recovery, and job-link operations use company + owner. Remove the zero-GUID ownership default after backfill. |
| `lead_scraper.schedules` | User-owned within a company | `owner_user_id` | Add `company_id`; lists, mutations, due-schedule claims, and generated jobs remain in that company. |
| `lead_scraper.alembic_version` | Platform-global technical metadata | Migration revision | No tenant key. Never expose through application APIs. |

## 3. ASP.NET API and repository trace

### Authentication and identity

| API | Current authorization | Current data scope | Target authorization |
|---|---|---|---|
| `POST /api/auth/login` | Anonymous, IP rate-limited | Global user lookup | Global identity authentication. Return eligible companies or require a subsequent company selection. No tenant is trusted from credentials alone. |
| `GET /api/auth/me` | Authenticated JWT | Claims snapshot | Return platform role plus active company context, membership role, permissions, and available-company summaries. |
| `POST /api/auth/change-password` | Authenticated JWT | Current global user | Self only. Remains platform-global. Reissue context-aware token/session. |

Current issue: JWTs contain global roles/modules and are not backed by a company membership. Account or permission changes are not revalidated on every request.

### Prospect and suppression APIs

| API | Current repository/tables | Current scope | Target authorization |
|---|---|---|---|
| `POST /api/prospects` | `ProspectsRepository`; prospects, unsubscribe emails | Module only; global insert and duplicate checks | Company User with `prospects.create`; assign verified company and caller ownership. Internal delivery uses an authorized service/company context. |
| `GET /api/prospects` | `ProspectsRepository` | Module only; global page | User: own/assigned rows. Company Admin: all company rows with optional user filter. Super Admin: explicit selected-company scope. |
| `PATCH /api/prospects/{id}/status` | `ProspectsRepository` | Module only; ID lookup | Same-company resource authorization plus update permission; User limited to own/assigned row. |
| `PATCH /api/prospects/{id}/email-content` | `ProspectsRepository` | Module only; ID lookup | Same-company resource authorization plus update permission; User limited to own/assigned row. |
| `POST /api/internal/prospects/duplicates:lookup` | `ProspectsRepository`; prospects and suppression | Any user with prospects module; global email lookup | Service-only or explicitly authorized internal permission; match only within verified company. |
| `GET /api/dnd-emails` | `DndEmailsRepository` | Prospects module; global list | Company Admin or compliance permission; company-only. Ordinary users should not receive the full company suppression list by default. |
| `POST /api/unsubscribe/direct` | Direct SQL | Anonymous; globally searches/updates matching email | Anonymous but requires signed company/campaign/unsubscribe context; modify only the resolved company. Remain rate-limited and idempotent. |

Repository gaps: every `ProspectsRepository`, `DndEmailsRepository`, and unsubscribe query is currently unscoped. Prospect idempotency and normalized-email unique indexes are global and must become company-scoped.

### Live Feed and activity APIs

| API | Current repository/tables | Current scope | Target authorization |
|---|---|---|---|
| `GET /api/live-feed` | `LiveFeedRepository` | Module only; global page | User: own/assigned rows. Company Admin: company rows with optional user filter. Super Admin: explicit company. |
| `POST /api/live-feed/{id}` | `LiveFeedRepository`; prospects + live feed | Module only; global numeric ID | Same-company resource authorization and update permission. Ownership inherited from prospect. |
| `GET /api/activity-logs` | `ActivityLogsRepository` | Module only; global page | User: events visible for own authorized resources. Company Admin: company audit stream. Super Admin: explicit company or separately authorized platform audit view. |
| `POST /api/activity-logs/scraper-run` | `ActivityLogsRepository` | Scraper module | Internal/service action or caller-owned job event; stamp company, actor, subject owner, and job. |

Database triggers currently put only actor display text into activity logs and enqueue realtime events without tenant or user identity.

### Offer APIs

| API | Current repository/tables | Current scope | Target authorization |
|---|---|---|---|
| `GET /api/offers` | `OffersRepository` | Offers module; global list | Any company member with `offers.read`; company library only. |
| `POST /api/offers` | `OffersRepository` | Offers module; global insert | `offers.create` in company; record immutable creator user ID. |
| `PATCH /api/offers/{id}/status` | `OffersRepository` | Offers module; global ID | `offers.activate` in same company; approval constraint remains. |
| `PUT /api/offers/{id}` | `OffersRepository` | Offers module; global ID | `offers.update` in same company. |
| `DELETE /api/offers/{id}` | `OffersRepository` | Offers module; global ID | `offers.delete` in same company. |
| `GET /api/offer-approvals/pending` | `OffersRepository` | Approval module; global list | `offers.approve` in company; company rows only. |
| `POST /api/offer-approvals/{id}/review` | `OffersRepository` | Approval module; global ID | `offers.approve` in same company; record reviewer user ID. |

### User and configuration APIs

| API | Current repository/tables | Current scope | Target authorization |
|---|---|---|---|
| `GET /api/users` | `WorkspaceUsersRepository` | Super Admin; every global user | Company Admin lists memberships/users in own company. Super Admin lists within explicit selected company or uses a separate platform search. |
| `POST /api/users` | `WorkspaceUsersRepository` | Super Admin creates global identity and role | Company Admin invites/creates membership for own company but cannot grant `super_admin`. Super Admin may create company admins. |
| `PATCH /api/users/{id}` | `WorkspaceUsersRepository` | Super Admin changes global status/role/modules/quota | Split global identity status from company membership status, company role, modules, and quota. Company Admin cannot modify users outside company or elevate to Super Admin. |
| `POST /api/users/{id}/reset-password` | `WorkspaceUsersRepository` | Super Admin | Prefer self-service reset. Administrative reset requires same-company admin or Super Admin, forced rotation, audit, and no disclosure beyond authorized actor. |
| `GET /api/background-services` | `BackgroundServicesRepository` | Super Admin; global config | Company Admin with integration-management permission reads masked company webhook config. Platform scraper credentials remain Super Admin-only. |
| `PUT /api/background-services` | `BackgroundServicesRepository` | Super Admin; global config | Split company webhooks from platform scraper/provider configuration; authorize each separately and audit changes. |
| `POST /api/background-services/scraper/dispatch` | `BackgroundWebhookDispatcher` | Scraper module | Add verified company and actor envelope; sign outbound request; authorize scraper execution in company. |
| `POST /api/background-services/send-email/dispatch` | `BackgroundWebhookDispatcher` | Prospects module | Add verified company, actor, and resource envelope; company-scoped webhook and send permission. |

### Lead-chat gateway APIs

| API | Current scope | Target authorization |
|---|---|---|
| `GET /api/lead-chat/quota` | Caller user ID; global user quota | Membership/company quota plus user quota in verified company. |
| `GET /api/lead-chat/conversations` | Caller-owned via user ID | Company + caller ownership. Company Admin receives another user's list only through an explicit audited user filter and permission. |
| `POST /api/lead-chat/messages` | Caller user forwarded; ownership map maintained | Stamp verified company + caller; validate any existing conversation by company + owner before forwarding. |
| `GET /api/lead-chat/conversations/{id}` | Ownership-map check | Company + owner resource authorization. Company Admin view requires explicit permission/context. |
| `GET /api/lead-chat/jobs/{id}` | Ownership-map check | Company + owner resource authorization. |
| `POST /api/lead-chat/jobs/{id}/cancel` | Ownership-map check | Company + owner resource authorization and cancel permission. |
| `POST /api/internal/lead-search/jobs/{id}/progress` | Prospects module; resolves owner and broadcasts | Service-to-service authentication. Validate company/job relationship and publish to company/user group. Ordinary user JWTs must not call internal endpoints. |

The gateway currently provides useful user-level ownership checks, but `app_config.lead_chat_resource_owners` has no company boundary.

## 4. Python lead-engine API trace

The FastAPI service currently has no request authentication/authorization dependency. The .NET service is expected to be the gateway, but the Python routes accept IDs from request/query data. Network isolation alone is not an authorization boundary.

| API | Current scope | Target authorization/context |
|---|---|---|
| `GET /health` | Public liveness | Public/internal liveness; no tenant data. |
| `GET /metrics` | Process metrics | Infrastructure-only; prevent tenant-sensitive labels and restrict network access. |
| `GET /api/v1/conversations?owner_user_id=` | Trusts query owner ID | Authenticated service identity plus signed/verified company and actor context; repository filters company + owner. |
| `GET /api/v1/conversations/{id}` | Global ID lookup | Service identity; company + permitted owner lookup. |
| `POST /api/v1/conversations/messages` | Trusts message `user_id` | Service identity; verified company + actor supplied in protected envelope, not ordinary client JSON. |
| `GET /api/v1/jobs/quota/daily` | Trusts owner query ID and supplied limit | Service identity; company membership/quota context. |
| `GET /api/v1/jobs/{id}` | Global ID lookup | Service identity; company + resource authorization. |
| `POST /api/v1/jobs/{id}/cancel` | Global ID mutation | Service identity; company + resource authorization. |
| `POST /api/v1/jobs` | Trusts `user_id` in request | Service identity; stamp verified company and actor. |
| `POST /api/v1/jobs/from-file` | No user/company parameter in route | Service identity; verified company/actor required; file limits remain. |
| `POST /api/v1/jobs/from-text` | Request-derived user data | Service identity; verified company/actor required. |
| `POST /api/v1/schedules` | Trusts owner in body | Service identity; verified company/actor. |
| `GET /api/v1/schedules` | Global list | Company + owner/admin policy. |
| `GET /api/v1/schedules/{id}` | Global ID lookup | Company + owner/admin policy. |
| `PATCH /api/v1/schedules/{id}` | Global ID mutation | Company + owner/admin policy. |
| `POST /api/v1/schedules/{id}/run-now` | Global ID mutation/job creation | Company + owner/admin policy; generated job inherits company and owner. |

## 5. Worker, queue, scheduled-task, and service trace

| Path | Current identity carried | Target identity and rule |
|---|---|---|
| In-process `JobWorker` | Claimed job ID; job has owner user | Load/claim by job ID + company; every child operation remains in job company. |
| `CandidateWorker` | Candidate/job relationship | Claim and update company-scoped candidates; per-user concurrency must be per company + user. |
| `DeliveryWorker` | Candidate/job; service login is global | Deliver with company + owner context. Service credential may act only for the supplied authorized company. |
| `JobReconciliationWorker` | Stale job ID | Republish exact job with company context or resolve it in a fail-closed worker transaction. |
| `SchedulerWorker` | Global due-schedule scan | Claim due schedules across companies as a privileged system worker; each created job inherits schedule company/owner. Fairness and quotas apply per company. |
| Celery `ecusa_lead_engine.process_job` | Message contains only `job_id` | Prefer `{job_id, company_id}` plus authenticated producer metadata; worker verifies message company against database before processing. |
| Temporal `LeadJobWorkflow` | Workflow input contains only `job_id`; workflow ID is `lead-job-{id}` | Include company in verified activity context and search attributes; activity verifies database relationship. Do not trust workflow input alone. |
| Job publisher | Job ID and log-only correlation ID | Publish company + job; company becomes part of logs, metrics, quotas, and dead-letter investigation. |
| Job coordinator | Exact job ID | Load company once from durable job, then require it on candidate/discovery/filter/crawl/verify/reserve/deliver operations. |
| Conversation-to-job creation | Owner user ID | Conversation company and owner copied atomically to job. |
| Schedule-to-job creation | Schedule owner user ID | Schedule company and owner copied atomically to job. |
| Prospect delivery to .NET | Global service JWT, payload, idempotency key | Service token + protected tenant context; idempotency is company-scoped. |
| Duplicate lookup from Python | Service/global credentials | Company-scoped service call; never query global prospect/suppression data. |
| Progress emission to .NET | Job ID and progress | Include/verify company; publish only to company/user SignalR groups. |

All repository and worker operations currently use job/candidate identifiers as their main execution boundary. This is good lineage but is not tenant authorization until the durable parent has `company_id` and every direct lookup is constrained or protected by database policy.

## 6. Webhook and outbound HTTP trace

| Outbound path | Current behavior | Target requirement |
|---|---|---|
| Configurable scraper webhook | Global URL; forwards arbitrary JSON object | Company-specific URL; envelope contains company, actor, request ID, timestamp; signed request; retries/idempotency scoped to company. |
| Configurable send-email webhook | Global URL; forwards arbitrary JSON object | Company-specific URL; verified company/resource envelope; signed request; no cross-company prospect data. |
| ASP.NET to lead engine | Sends user/resource IDs without service authentication | Authenticate service-to-service calls and carry protected company + actor context. Reject direct/untrusted tenant headers. |
| Python to ASP.NET login | Shared service username/password; cached JWT | Dedicated service identity with least privilege. It must not acquire ordinary Super Admin data access. |
| Python prospect delivery | Global service JWT and idempotency key | Company-authorized service context; tenant-scoped idempotency and duplicate checks. |
| Python progress callback | Bearer token to internal endpoint | Dedicated internal scope/audience, company/job verification, replay-resistant event ID. |

## 7. SignalR and database event trace

| Event/path | Current audience | Target audience |
|---|---|---|
| `ProspectCreated` | Global `module:prospects` group | `company:{companyId}:module:prospects`, optionally owner-user group only for ordinary users. Payload must include no unauthorized company data. |
| `LiveFeedRecordCreated` | Global `module:live_feed` group | `company:{companyId}:module:live_feed`, with owner filtering where required. |
| `LiveFeedRecordUpdated` | Global `module:live_feed` group | Same company/owner rule. |
| `LeadSearchJobProgress` | `user:{userId}` | `company:{companyId}:user:{userId}`; Company Admin monitoring uses a separate authorized company-admin group if implemented. |
| SQL prospect/live-feed triggers | Enqueue event type + numeric record ID | Stamp company and owner into audit/event rows from inserted records. |
| `LeadPulseSqlServerListener` | Polls all events and broadcasts global module groups | Privileged cross-company poller; loads event company and publishes only to matching groups. |

Critical current gap: a member of any future company with the relevant module would join the same global SignalR group and receive another company's events.

## 8. Cache, browser storage, exports, logs, and metrics

### Caches and stored client state

| State/cache | Current scope | Target treatment |
|---|---|---|
| `ecusa-access-token` in session storage | Browser session | Token/session must identify selected company or reference a server-side session. Clear on company switch and logout. |
| `ecusa-lead-chat-conversation-id` | Browser session, not keyed by company/user | Key by authenticated user + company or clear on company switch. Server authorization remains mandatory. |
| `ecusa-lead-chat-job-id` | Browser session, not keyed by company/user | Key by authenticated user + company or clear on company switch. |
| `ecusa-active-page` | Browser session | UI-only; may remain global, but invalid pages must be rejected after role/company changes. |
| `energy-center-theme` | Browser local storage | Platform-neutral preference; no tenant treatment required. |
| SignalR seen-event/record sets | In-memory per browser service | Clear on company switch; event IDs should be globally opaque or company-qualified. |
| Browser-policy DNS cache | In-memory process cache keyed by hostname | Platform infrastructure cache; no tenant data. Keep bounded and follow SSRF policy. |
| Local ZIP-location cache/data file | Process/file reference data | Platform-global reference data; no tenant data. |
| Provider/auth token cache | Python process shared service JWT | Platform service credential only. Never cache tenant authorization based solely on a token without company in the key/context. |

No Redis/application response cache was found. Any future cache containing tenant-varying values must include `company_id` and relevant permission/user dimensions in its key.

### Exports

The Angular application creates Excel exports in the browser for Live Feed, Prospects, and Activity Logs from API-loaded rows.

Target rule:

- Export permission is distinct from read permission.
- Export only rows returned under current verified company/user scope.
- Company Admin may export company data only with explicit permission.
- Super Admin export requires explicit company context; bulk cross-company export is a separate platform permission and audit event.
- Log company, actor, filters, row count, and export time without logging sensitive row contents.

### Logs and metrics

- Current logs frequently contain `job_id`, `candidate_id`, status, and correlation ID, but no company ID.
- Add company ID to structured logs after it is verified or loaded from the database.
- Do not treat a logged/requested company ID as proof of authorization.
- Avoid high-cardinality company labels in Prometheus metrics; use logs/traces for tenant investigation unless bounded aggregation is designed.
- Never log webhook secrets, provider keys, passwords, JWTs, prospect bodies, or full sensitive tenant payloads.

## 9. Final target authorization matrix

Legend: `Own` = own/assigned records in active company; `Company` = all records in active company; `Platform` = cross-company only through explicit audited platform mode; `—` = denied.

| Capability | Company User | Company Admin | Super Admin | System/service |
|---|---:|---:|---:|---:|
| Sign in/change own password | Self | Self | Self | Dedicated service authentication only |
| View own profile/membership | Own | Own | Own | Minimum identity claims only |
| List companies | Assigned companies only | Assigned companies only | Platform | Explicit operational scope only |
| Create/suspend company | — | — | Platform | Provisioning service if separately authorized |
| View company settings | Permitted settings only | Company | Platform with selected company | Configuration service only |
| Update company settings | — unless explicit permission | Company | Platform with selected company | Configuration service only |
| Manage platform provider credentials | — | — | Platform | Secret-management service only |
| List company memberships/users | — by default | Company | Platform with selected company | Identity service only |
| Invite/create company membership | — | Company, excluding Super Admin grant | Platform | Identity service only |
| Change company role/modules/quota | — | Company, within grant ceiling | Platform | Identity service only |
| Suspend company membership | — | Company; cannot remove last admin or self-lock improperly | Platform | Identity service only |
| Grant/revoke Super Admin | — | — | Restricted Super Admin operation with step-up/audit | — |
| Read prospects/live feed | Own + permission | Company + permission | Selected company | Authorized worker/service scope |
| Create/update prospects | Own + permission | Company + permission | Selected company | Authorized delivery/import scope |
| Delete prospects | Explicit permission, normally — | Company + permission | Selected company | Retention service only |
| Read company suppression list | — by default | Company + compliance permission | Selected company | Send/compliance service |
| Public unsubscribe | Signed link/context only | Same public path or admin compliance action | Same or selected-company action | Authorized mail service |
| Read offers | Company + permission | Company + permission | Selected company | Authorized send service |
| Create/update/delete offers | Permission-based | Company + permission | Selected company | — by default |
| Approve/reject offers | Explicit approval permission | Company + approval permission | Selected company | — |
| Read activity/audit logs | Own-resource events if permitted | Company | Selected company; platform audit separately | Audit pipeline append/read as authorized |
| Create/list/recover conversations | Own | Company view only through explicit user filter/permission | Selected company/user | Lead-engine service |
| Create/read/cancel jobs | Own | Company view/control with permission | Selected company/user | Worker/orchestrator scope |
| Create/read/update/run schedules | Own | Company view/control with permission | Selected company/user | Scheduler scope |
| View another user's data | — | Company, explicit user filter | Selected company/user | Only if service purpose requires it |
| Configure/dispatch company webhooks | — unless explicit permission | Company + integration permission | Selected company | Webhook dispatcher |
| Receive SignalR business events | Own/company-authorized subset | Company-authorized stream | Selected-company stream | Publisher only |
| Export data | Own + export permission | Company + export permission | Selected company; cross-company export separately restricted | Export service scope |
| Cross-company read/write | — | — | Explicit, reasoned, audited platform operation | Only dedicated platform jobs with documented scope |

### Permission evaluation order

Every tenant-owned operation must pass all applicable checks:

```text
Authenticated identity
  AND active account
  AND verified active-company context
  AND active company membership (unless explicit Super Admin platform path)
  AND required action permission
  AND resource.company_id == active company
  AND (owner/assignment check OR company-admin/platform permission)
```

Failures must be fail-closed. Resource lookups should normally return `404` for unauthorized cross-company identifiers to avoid disclosing their existence.

## 10. Confirmed gaps and Phase 2+ acceptance requirements

1. No current table contains a company/tenant identifier.
2. Global role/module assignments cannot represent per-company permissions.
3. Nearly all ASP.NET business repositories query globally.
4. The Python API has no request authentication dependency and accepts owner identifiers from requests.
5. Lead-chat ownership is user-aware but not company-aware.
6. SignalR prospect and live-feed groups are global by module.
7. SQL triggers and realtime event rows carry no company or owner context.
8. Webhook configuration is global, and dispatch payloads have no protected tenant envelope or signature.
9. Celery and Temporal dispatch carry only job ID; tenant context is absent from messages and observability.
10. Scheduler and worker scans are intentionally global operational scans but have no durable tenant boundary to preserve.
11. Public unsubscribe searches globally by email and active suppression uniqueness is global.
12. Prospect email uniqueness, idempotency, job correlation IDs, and other business uniqueness rules are not tenant-scoped.
13. Browser conversation/job state is not namespaced by company.
14. Client-side exports have no distinct export permission or export audit event.
15. No cross-tenant negative authorization suite exists.

Phase 2 and later work must preserve this document as the authorization contract. Any intentional exception requires a documented data classification, explicit permission, audit behavior, and negative isolation test.
