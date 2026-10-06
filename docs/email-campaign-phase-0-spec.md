# Email Campaign Phase 0 Specification

Status: confirmed for implementation

## Purpose

Add one `Create Email Campaign` action to Prospects. It opens a guided campaign flow; users do not need to select rows or apply table filters first.

## First-release rules

- A campaign belongs to one company and one creating workspace user.
- The sender chooses one connected mailbox when creating the campaign. That mailbox remains fixed after launch.
- A campaign contains one to five ordered email steps.
- Each step after the first has its own delay. The UI may express a delay in hours, days, or business days; persistence will use one normalized duration.
- Campaigns support `Draft`, `Scheduled`, `Running`, `Paused`, `Completed`, and `Cancelled` states.
- A launched campaign may be paused, resumed, or cancelled. A cancelled campaign cannot resume.
- Editing recipients or email steps after launch is out of scope for the first release. A user can duplicate the campaign instead.

## Audience flow

After clicking `Create Email Campaign`, the user chooses one of:

1. All eligible prospects.
2. One existing prospect category, represented by the prospect `type` field.
3. A custom audience built with filters inside the campaign flow.

The system shows eligible and excluded counts before the user confirms the audience.

## Eligibility

A prospect is eligible only when all of the following are true at launch:

- The prospect is visible within the current company and owner scope.
- The prospect has a non-empty, normalized email address.
- The prospect has not opted out and the normalized address is not actively suppressed.
- The prospect is not already active in another campaign.

The launch operation stores a snapshot of eligible prospect IDs. Prospects that match later are not added automatically, and changes to a category do not change membership.

Suppression is stronger than the snapshot: unsubscribe, bounce, reply, conversion, or manual removal can still stop an enrollment after launch.

## Stop rules

Before every send, the system stops future steps for that prospect when any of these conditions is true:

- A reply was received.
- The recipient unsubscribed.
- The address produced a permanent bounce.
- The prospect was explicitly marked converted or won.
- A workspace user removed the prospect from the campaign.

Stopping one prospect does not stop the rest of the campaign. Pausing or cancelling the campaign affects every active enrollment.

The existing product does not yet expose a converted/won prospect state. The campaign data model must support `Converted` as a stop reason, but Phase 7 will connect it only when an explicit conversion event exists; it must not infer conversion from an email open or click.

## Sending rules

- Sending respects the campaign timezone, allowed weekdays, sending window, and mailbox limits.
- Eligibility and suppression are rechecked immediately before delivery.
- Every campaign-step delivery has a stable idempotency key so retries cannot send it twice.
- A temporary provider or network failure is retried safely; a permanent failure stops or fails only the affected enrollment.
- Test emails are never counted as campaign sends and never advance an enrollment.

## Personalization and content

- Initial personalization supports fields already owned by Prospects, such as prospect name, company/name, category/type, and location data.
- Every personalization field requires safe fallback text when its prospect value is absent.
- The stored email content includes formatted HTML and a plain-text alternative.
- The existing unsubscribe behavior and company footer remain mandatory.

## Permissions and auditability

- Existing prospect tenant and owner scoping applies to audience preview, launch, reporting, and individual enrollment access.
- Campaign viewing, editing, launching, pausing, and stopping require explicit prospect/campaign permissions.
- Launches, state changes, manual removals, and terminal stop reasons are auditable.
- Logs and error messages must not expose full email bodies or mailbox secrets.

## Explicitly deferred

- More than five sequence emails.
- Multiple sending mailboxes in one campaign.
- A/B testing.
- Conditional branches based on opens or clicks.
- AI-generated content.
- SMS, calling, or social-network steps.
- Automatically enrolling future prospects.
- Editing a running campaign's audience or content.

These are extension points, not requirements for the initial schema or APIs.

## Phase 0 acceptance

Phase 0 is complete when this specification and `PRODUCT.md` agree, and Phase 1 can derive database constraints without inventing additional product behavior.
