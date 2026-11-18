# Website Leads

Company access is off by default. The saved company toggle is the only module-wide enable/disable control. No website or company is automatically enabled and no existing prospects are enrolled or modified.

## Release order

1. Back up the production database. Deploy the backend with migration `055_website_leads.sql`, included in the existing idempotent startup migration runner. Do not run the disposable-test bootstrap against production.
2. Leave company access disabled in Control Center until staging verification is complete. The worker only claims requests for enabled, active companies.
3. Deploy the CRM and Control Center frontends together. Super Admin opens Companies → Manage → Website Leads module and explicitly enables the selected company. A company admin cannot grant company access. Staff need role-based website_leads.read permission; no separate user-module assignment is required. Configuration and retries require management permission. Super Admin and company admins still require the company switch.
4. No environment feature flag is required. Company access changes take effect on backend requests without restarting. Refresh the CRM sidebar after changing access. Start with one pilot company and approved test recipients.
5. In that company's CRM, open Website Leads → Websites & resources. Save a website with its exact HTTPS origin and an existing connected sending account. Add resources while leaving the website paused until setup is complete.
6. For ScaleCarePros, use codes `load-to-cash-guide` and `profit-leak-scorecard`. Suggested download pages: `https://scalecarepros.com/resources/load-to-cash-guide/thank-you/` and `https://scalecarepros.com/resources/profit-leak-scorecard/thank-you/`. Messages are plain text; `{{download_url}}` inserts the configured link. A missing placeholder appends the link. No attachments, marketing subscription, tracking pixels or automatic campaigns are added.
7. Select the saved website and create its private connection key. It is displayed once. Store it in the website host's secret settings, never in HTML or browser JavaScript. Replacing/revoking a key immediately invalidates the old key for new authentication.
8. On the website server set `PUBLIC_SITE_URL`, `CRM_RESOURCE_API_URL` and `WEBSITE_RESOURCE_KEY` using `.env.example`. The Node server or an equivalent private server route must handle `/api/resources`; static hosting alone is insufficient. Enable the website and resources, then test the direct campaign links.
9. Confirm capture, queued state, selected sender, SMTP acceptance, disabled-company rejection, account-limit handling and the existing campaign flow before using campaign traffic.

## Delivery and limits

One configured account is selected per website. A request snapshots the sender ID, email content and download link. Configuration changes do not silently alter queued content. An admin may explicitly retry a failed/account-limit request with another connected company account. Limits are rechecked, not bypassed, on retry. Account-limit requests do not switch accounts or resume automatically. UTC defines the existing daily reset.

`website_leads.email_usage` combines campaign usage with resource reservations, sent messages and unresolved deliveries. Existing company and mailbox limits stay authoritative. Campaign-specific counts, schedules and audiences stay separate. Existing mailbox-test/manual-inbox counting policy is unchanged; these paths were not previously part of campaign quota accounting. This is an application cap, not a guarantee of the email provider's actual daily allowance.

SQL company/account locks coordinate campaign and website reservations. Temporary SMTP rejection receives at most three total automatic attempts; other known failures are held for staff, with a five-attempt lifetime ceiling. Unknown SMTP outcomes and expired sending leases require review rather than automatic resend. Review actions explicitly record sent/not-sent without sending again. Provider acceptance is not proof of inbox delivery. Disable/revoke does not recall a message already handed off or an in-flight authenticated request.

Existing connected-account transfers soft-remove the old account and create a new ID. Historical company references remain intact; queued requests using the removed account fail safely and require explicit reassignment. No credentials are duplicated in Website Leads.

## Safeguards and operations

Company ownership is enforced with composite foreign keys and tenant-filtered queries. Server-to-server intake uses a hashed random website key; it does not trust browser-supplied company/account IDs. Website origin matching is an additional check, not authentication. Both sides validate input; the CRM bounds request size and company/contact intake rates. Website abuse limits are process-local: configure shared edge rate limits before multiple website instances, and do not blindly trust forwarded client-IP headers.

Keep request email/content visible only to authorized staff. Application logs contain request IDs/error categories rather than secrets or addresses. The existing audit stream records access, configuration, key rotation and manual delivery actions. Company switching clears the new screen and secret state. Settings and manual actions use optimistic concurrency checks.

Set retention and removal schedules before broad rollout: delete old delivery attempts before associated requests, then remove contacts with no retained requests. Retain non-personal audit records as required. Do not cascade-delete existing companies/prospects or store raw browser/IP payloads in resource records. No automated purge job is included until the owner sets a retention period.

Monitor pending age, failed/account-limit/review requests and sender health. Start the feature on one company, check database latency and existing campaign throughput, then enable others individually. Backups and restoration tests remain the host operator's responsibility.

## Stop and rollback

Disable one company in Control Center to reject new intake and new worker claims; data remains. Disable a website to pause only it. Disable company access in Control Center to stop that company’s resource intake and new sends while leaving campaigns running. Roll back application releases together; keep the additive tables/view and migration data rather than dropping them under active traffic. Already accepted SMTP sends cannot be undone.

## Verification

Run normal .NET tests and frontend builds. `scripts/test-website-database.py` creates a uniquely named disposable database on local SQL Server with Windows authentication, applies the .NET schema (with an empty scraper dependency), reruns migration 055 and runs the complete .NET test suite. It removes only that disposable database afterward. It requires local create-database permission and pyodbc. HTTP test hosts explicitly replace the SQL connection factory with the disposable database, preventing startup migrations from inheriting a normal CRM connection. Existing campaign test fixtures retain audit triggers and supply required lifecycle timestamps; prospect checks use the current C# normalizer rather than migration-only SQL helpers.

Verified November 15, 2026: 194 .NET tests pass with no skips; CRM and Control Center production builds pass; the website's 37 tests pass. Browser checks use simulated company/account data, not real contact records or SMTP sends. A final inspection of connected ECUSA found migration 055 already applied, with all seven new tables empty and no enabled companies. No resource request or email was created there. Activation, a real approved-recipient delivery test and production monitoring remain separate rollout steps.

The existing dependency graph reports moderate/high security advisories for `System.Security.Cryptography.Pkcs` 10.0.0 during backend builds. No dependency upgrade was included in this feature; review those advisories before production rollout.
