# LeadPulse

**Implementation status:** Implemented on August 21, 2026. The future dedicated Live Feed popup remains intentionally deferred.

## Future SignalR real-time update plan

LeadPulse is the planned real-time data and notification pipeline for LeadForge.

**Implementation trigger:** When the user says **"work on SignalR"**, read this entire file first and then implement the plan against the current codebase. Do not implement this plan before that request.

## Current flow

- The scraper inserts new leads directly into `lead_management.prospects` in PostgreSQL.
- The scraper does not insert through the ASP.NET Core API.
- The Angular Prospects and Live Feed screens currently fetch pages over HTTP.
- Users must currently refresh to see newly inserted data.

Because the scraper bypasses the API, broadcasting only from `ProspectsController` or `ProspectsRepository` will not detect every new lead. PostgreSQL must notify the backend when a committed insert occurs.

## Required behavior

### New prospect

When a row is committed to `lead_management.prospects` from any source:

1. Detect the new row without manual refresh.
2. Notify the ASP.NET Core backend.
3. Broadcast an authenticated SignalR event to connected Angular clients.
4. Refresh or safely merge the affected Prospects data, counts, and dashboard metrics while preserving active filters and pagination.
5. Show an in-app notification such as `New prospect created: EC-12345 — Prospect Name` when Live Notifications are enabled.
6. Update the notification bell count/list with the new-prospect notification.
7. Deduplicate events by prospect ID so reconnects or retries do not create duplicate rows or notifications.

### Live Feed

Live Feed records must also appear in real time without manual refresh when the database operation underlying `lead_management.get_live_feed` creates or changes a feed event.

Before implementing this part, inspect the PostgreSQL objects used by `lead_management.record_email_opened` and `lead_management.get_live_feed` to identify the actual source table. Create the database notification on that source rather than guessing a table name.

The first SignalR implementation should update the Live Feed table and counts in real time. A dedicated Live Feed popup is a **later phase** and must not be added until the user explicitly requests it.

## Recommended architecture

```text
Scraper
   |
   v
PostgreSQL prospects/live-feed source tables
   |
   | AFTER INSERT/UPDATE trigger + pg_notify(event channel, row ID)
   v
ASP.NET Core BackgroundService using a dedicated Npgsql LISTEN connection
   |
   | Load the complete committed record and authorize the event audience
   v
Authenticated SignalR Hub
   |
   v
Angular real-time service
   |-------------------|--------------------|
   v                   v                    v
Prospects UI       Dashboard data       Notifications
   |
   v
Live Feed UI (with popup reserved for a later phase)
```

SignalR does not run in PostgreSQL. PostgreSQL only emits a small change notification; the ASP.NET Core backend owns the SignalR Hub and Angular owns the SignalR client.

## Database work

1. Add an `AFTER INSERT` PostgreSQL trigger on `lead_management.prospects`.
2. Publish a small payload—preferably only the prospect ID—to a clearly named channel such as `lead_management_prospect_created`.
3. Ensure notification occurs only for a committed transaction. PostgreSQL delivers `NOTIFY` after commit.
4. Create the equivalent notification for the actual Live Feed source after its schema is inspected.
5. Keep the database migration/script in source control and make it safe to run repeatedly where practical.

Do not put the complete prospect record in a PostgreSQL notification payload. The backend should fetch the authoritative record by ID after receiving the notification.

For stronger guaranteed delivery in a later production-hardening phase, replace or supplement transient `LISTEN/NOTIFY` messages with a transactional outbox table. Regardless of the mechanism, reconnecting clients must re-fetch their current pages to catch anything missed while disconnected.

## Backend work

1. Register ASP.NET Core SignalR and map an authenticated hub, for example `/hubs/leads`.
2. Protect the hub with the existing JWT authentication and authorization rules.
3. Add a hosted PostgreSQL listener that:
   - maintains a dedicated open Npgsql connection;
   - executes `LISTEN` for the prospect and Live Feed channels;
   - reconnects with bounded backoff after connection failures;
   - validates the event payload;
   - loads the complete row through repository/data-access code;
   - broadcasts a typed event through `IHubContext`;
   - logs failures without exposing lead details or credentials.
4. Use one authoritative database-triggered path for prospect insert events. Do not separately broadcast API-created prospects, because the database trigger will already see those inserts and a second broadcast would duplicate the event.
5. Suggested event names:
   - `ProspectCreated`
   - `ProspectUpdated` if update support is later requested
   - `LiveFeedRecordCreated`
   - `LiveFeedRecordUpdated` if the source operation updates an existing record
6. Suggested envelope fields:
   - `eventId`
   - `eventType`
   - `occurredAt`
   - `recordId`
   - `record` containing the same API DTO shape already used by Angular

## Frontend work

1. Add the official `@microsoft/signalr` client package.
2. Create one application-level real-time service rather than opening a connection per component.
3. Start the connection only after authentication and supply the current JWT with `accessTokenFactory`.
4. Stop and clear the connection on logout.
5. Enable automatic reconnect and show a subtle connection state only if useful.
6. Register event handlers before starting the connection.
7. On `ProspectCreated`:
   - update or re-fetch the visible Prospects page without changing the user's filters/page unexpectedly;
   - refresh prospect totals and relevant dashboard metrics;
   - create the in-app notification if Live Notifications are enabled;
   - update the notification bell;
   - deduplicate using `eventId` and prospect ID.
8. On a Live Feed event:
   - update or re-fetch the visible Live Feed page and counts;
   - preserve filters and pagination;
   - do not display the future dedicated Live Feed popup yet.
9. After initial connection and after every successful reconnect, re-fetch the currently relevant pages so temporary disconnections cannot leave stale data.

## Notification behavior

- New prospect notifications are part of the first implementation.
- Respect the existing `liveNotifications` preference.
- Replace the currently hard-coded notification-button message/count with real notification state.
- Notifications should identify the prospect safely using display ID and name.
- Avoid showing duplicate notifications for the same insert.
- The future Live Feed popup is tracked separately and remains disabled until explicitly requested.

## Security and operational requirements

- Require authentication for the SignalR Hub.
- Reuse the existing allowed frontend origin/CORS configuration.
- Never include database credentials, JWTs, or private configuration in SignalR payloads or logs.
- Limit broadcasts to the intended authenticated users or groups if tenant/team separation is introduced.
- Handle expired tokens and reconnect after authentication is renewed.
- Add health/logging visibility for the PostgreSQL listener and SignalR connection lifecycle.

## Acceptance criteria for the first implementation

- A scraper insert directly into `lead_management.prospects` becomes visible in the open application without manual refresh.
- Prospects data, totals, and relevant dashboard metrics become current.
- A single new-prospect notification appears and the notification bell updates.
- Live Feed changes become visible without manual refresh.
- Active filters and pagination are not unexpectedly reset.
- Reconnecting after a network interruption catches up through an HTTP refresh.
- Duplicate inserts are not shown from duplicate event delivery.
- Unauthorized users cannot connect to or receive Hub events.
- The Live Feed popup is not included in this phase.
- Existing manual refresh controls may remain as a fallback unless the user later requests their removal.

## Verification plan

1. Run the backend and frontend and sign in.
2. Insert a prospect directly into PostgreSQL using the same path as the scraper.
3. Confirm that the backend listener receives exactly one committed event.
4. Confirm that each connected authorized browser updates without refresh.
5. Confirm that the Prospects row/count/dashboard and notification bell update correctly.
6. Test while filters and a non-first page are selected.
7. Test two browser sessions for consistent broadcast behavior.
8. Stop and restart the backend/database connection and verify listener recovery and frontend catch-up.
9. Verify logout disconnects SignalR and prevents further events.
10. Test the real Live Feed source operation and confirm its table/count updates without adding the reserved popup.
