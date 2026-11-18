# Website → CRM → resource email: release QA

**Status: NOT RUN.** This is the manual acceptance plan, not a record of successful email delivery.

Run it on an HTTPS staging website and staging CRM. Use only owned test inboxes and test companies. Do not change production sender limits or use real campaign recipients to exercise failures.

## Test setup

- Company A: Website Leads enabled by Super Admin in Control Center.
- Company B: separate company, initially disabled.
- Users: Super Admin, Company A admin, Company A reader/manager with `website_leads.read` but no separate user-module assignment, and a user without read permission.
- Two connected test sender accounts belonging to Company A; another account belonging only to Company B.
- Two owned recipient inboxes or approved aliases. Record their addresses privately in the test evidence.
- Company A website configured with its exact HTTPS origin and one selected connected sender.
- Enabled resource codes: `load-to-cash-guide` and `profit-leak-scorecard`. Each has its own subject, message and working staging download link.
- Website host configured with `PUBLIC_SITE_URL`, `CRM_RESOURCE_API_URL` and private `WEBSITE_RESOURCE_KEY`. **No `WebsiteLeads__Enabled` setting is required.**
- Confirm staging mail workers are running. Use a controlled test mail server for rejection/timeout scenarios; never break a production mailbox to simulate them.
- Record baseline campaign status, next send times, contact details and account/company usage before testing.

For every case, record **Pass / Fail / Not run**, build/commit, tester, time, company, request ID and evidence. Never include tokens, private keys or mailbox passwords in screenshots or reports.

## First complete UI test — repeat for BOTH resources

1. Sign in to Control Center as Super Admin. Open Company A → Manage and turn Website Leads on.
2. Refresh the CRM in Company A. Confirm Website Leads appears in the sidebar without setting an environment flag.
3. Open Website Leads → Websites & resources. Verify the website, selected sender, resource code, email subject and download page.
4. Open that resource's website page in a private browser window. Use a campaign-tagged link, for example `?utm_source=qa&utm_medium=email&utm_campaign=release-check`.
5. Enter an owned recipient address and submit once. Note the submission time.
6. Confirm the website shows a saved/queued confirmation and the correct resource download. It must not claim inbox delivery.
7. Open CRM → Website Leads → Requests and refresh. Search for the recipient.
8. Confirm exactly one request, the correct resource, request time and `qa` source. Open Details and verify the selected sender and delivery history. Queued/Sending can pass too quickly to observe; the saved history must still be correct.
9. Wait for processing and refresh. Confirm Sent and a completed delivery attempt. Record elapsed time; agree an acceptable delivery time before release rather than assuming a guaranteed SLA.
10. Independently check the recipient inbox and spam folder. Confirm exactly one email from the selected sender with the expected subject, message and resource link. **CRM Sent alone is not proof of inbox delivery.**
11. Open the email link and download the file. Confirm the Guide is the four-page guide and the Scorecard is the two-page scorecard. Guide bonus links must not appear in the scorecard email by mistake.
12. Verify no prospect details, campaign enrollment or marketing subscription was created/changed by requesting the resource.

Required evidence: website confirmation, CRM request/details, recipient email with received time, working download, and baseline comparison. Repeat with a different test request for the second resource.

## Access and company separation

| ID | Action | Expected result |
|---|---|---|
| A01 | Turn Company A off, refresh its CRM, and open the module address directly. | Sidebar entry disappears; direct module data requests are denied. History remains stored. |
| A02 | Turn A on again and refresh. Do not restart either server. | Module becomes available. Company B remains unchanged. |
| A03 | Sign in as A's reader/manager with read permission and no `website_leads` entry in the user's module list. | Sidebar and request list work. Capability reports enabled=true and canManage=false. Setup/key/retry actions are denied. |
| A04 | Use a company user without read permission. Attempt direct access as well as sidebar navigation. | No module data access, even though the company is enabled. |
| A05 | Attempt to change company module access as a company admin or ordinary staff member. | Rejected. Only Super Admin can change the company toggle. |
| A06 | Request both resources using the same recipient in A, then inspect B. | One A contact with two requests; no A requests or history visible in B. |
| A07 | Switch companies while the module is open and while a request list is loading. | Old company data and any displayed connection key disappear. A late response cannot populate the new company's screen. |
| A08 | Try selecting or submitting B's mailbox/resource identifiers while working in A. | Rejected. No cross-company sender, resource or contact reference is saved. |

## Setup and connection

| ID | Action | Expected result |
|---|---|---|
| S01 | Save a valid HTTPS website, connected company sender and both resources. Refresh and reopen setup. | Settings persist; selected sender and resource codes match the website forms. |
| S02 | Submit invalid origin, missing sender, invalid resource code, HTTP download URL or blank message/subject. | Clear validation error; valid saved settings are not overwritten. |
| S03 | Create a connection key, reload setup, and inspect public website files and browser requests. | Secret is shown only when created, never returned again or exposed to the visitor. Browser calls the website's `/api/resources`, not SQL or mailbox services. |
| S04 | Revoke a key, then submit a fresh website request. Replace the key and update the website's private host setting. | Revoked key cannot accept new requests. New key works; old key remains invalid. |
| S05 | Use a wrong website origin or invalid key. | Request rejected; no contact/request/email is created. No secret details in errors. |
| S06 | Pause a website or a resource and try requesting it. | Fresh requests cannot be accepted for the paused item. Other enabled websites/resources are unaffected. |
| S07 | Open the same settings in two windows, save one, then save the stale version. | Stale write is rejected; it cannot silently overwrite the newer settings. |
| S08 | Change the resource message or download URL after a request is queued, before it sends. | Existing request retains its accepted content/link. A later request uses the new settings. |

## Capture and duplicate protection

| ID | Action | Expected result |
|---|---|---|
| C01 | Run the complete UI test above for each resource. | Correct saved request, selected sender, one received email and working resource link. |
| C02 | Submit empty/invalid email, an unknown resource, the hidden spam field, or an oversized request. | Invalid submission rejected; no email queued. Normal email-only form remains usable. |
| C03 | Double-click Submit and replay the same submission reference. | One saved request and at most one accepted delivery, not one per click/replay. |
| C04 | Simulate loss of the website response after the CRM saves, then retry without changing the email. | Same request reference is reused; no duplicate email task. No premature success message on the failed response. |
| C05 | Request the same resource/address again within five minutes using a new submission. | Existing recent request is reused; another resource is still allowed. |
| C06 | Submit the same address with different casing/outer spaces. | One normalized company contact. Do not strip Gmail dots or plus tags to manufacture matches. |
| C07 | Request a guide using an email already in Prospects or a running campaign. | Resource request is separate; existing prospect information, restrictions and campaign progress remain unchanged. |
| C08 | Submit campaign-tagged links. | Source is visible in the request UI. Source/medium/campaign are stored correctly; check the private database if fields are not displayed in the UI. No personal data belongs in campaign tags. |

## Sending limits and delivery failures

Use staging-only limits and a controlled mail server. Preserve the baseline before changing test allowances.

| ID | Action | Expected result |
|---|---|---|
| D01 | Use an account with remaining daily capacity. | Guide sends through that selected account and consumes one shared account/company slot. |
| D02 | Exhaust the selected test account, then request a resource. | Lead remains saved; status becomes Account limit reached. CRM explains that another account can be selected. No automatic account switch or email send. |
| D03 | Reach the company cap while the selected mailbox still has capacity. | Sending remains blocked; selecting another mailbox cannot bypass the company cap. |
| D04 | Have a campaign and resource request compete for the final shared slot concurrently. | Total reserved/sent usage cannot exceed the account or company cap. Run the automated concurrency test as well. |
| D05 | Retry a limit-held request with another connected A account, as an authorized admin. | Request is queued with the chosen account; capacity is checked again. No duplicate contact or silent change to other requests. |
| D06 | Disable/remove the chosen account before sending. | Request is held/failed with an account-related explanation. No fallback to an unrelated sender or another company. |
| D07 | Use a recipient on the existing suppression list or with an existing opt-out. | Request is Blocked; no email sent and no restriction removed. |
| D08 | Return a temporary SMTP rejection from the test server. | Bounded retries: at most three automatic attempts; eventual outcome/history is accurate. No campaign is paused by the resource failure. |
| D09 | Return a permanent rejection or authentication failure. | Failed state and safe error category; authorized retry available within the lifetime attempt ceiling. No false Sent state. |
| D10 | Simulate connection loss after possible SMTP acceptance, or expire a Sending claim. | Needs review; no blind automatic resend. Capacity stays conservatively accounted for until reviewed. |
| D11 | Review an uncertain request, choosing sent or not sent only after checking the test mailbox/server. | Review outcome and audit entry saved. Review action sends no extra email. Confirming not sent closes the request. |
| D12 | Turn company access off while a request is waiting. | No new resource claims/sends or new intake for that company. Existing saved data is retained. An already handed-off email cannot be recalled. |
| D13 | Turn company access on again, with the website/resource still enabled. | Eligible queued work can resume; sent requests are not sent again. Failed/limit-held requests still require the defined retry action. |
| D14 | Retry the same stale request from two CRM windows or exhaust the five-attempt lifetime allowance. | Conflicting/excess retries rejected; no second simultaneous send. |

## Existing CRM and security regression

| ID | Action | Expected result |
|---|---|---|
| R01 | Compare campaigns before/after the successful resource tests. | No change to audience, steps, schedules, enrollment or campaign-specific sent/open counts. Shared usage alone includes resource capacity. |
| R02 | Run a staging campaign before, during and after a resource failure. | Campaign continues under its existing rules; a website error does not pause it. |
| R03 | Check company switching, role access, connected account management, inbox and normal prospect actions. | Existing workflows still work; no new company data leaks or permission bypasses. |
| R04 | Check website `.env`, private server files, CRM source and connection secrets through public URLs and browser bundles. | Private files/credentials are not served. Public resource files remain intentionally public, not private/gated assets. |
| R05 | Check error messages, browser console and server logs during failures. | No tokens, keys, passwords or complete personal request payloads leaked. Request IDs and safe error categories are sufficient for diagnosis. |
| R06 | Check access changes, sender/resource edits, key rotation and manual retry/review in history. | Correct company/actor/time recorded; no secret key in audit text. |
| R07 | Repeat the website form and CRM setup/list on desktop, mobile and keyboard navigation. | Labels, focus, validation, loading and errors work. No inaccessible toggle or horizontal overflow. |
| R08 | Restart staging services and refresh all three frontends. | Company choices/settings and queued work persist. No global environment flag is needed and no sent request is duplicated. |

## Automated checks before push

Website, from its project folder:

```powershell
node build.mjs
node --test
```

CRM, from `D:\Dev\FullStack\EnergyCenterUSA`:

```powershell
npm run build
npm run build:control-hub
& .\.venv\Scripts\python.exe .\scripts\test-website-database.py
```

The database test script requires local SQL Server, Windows create-database permission and pyodbc. It creates and removes a disposable test database; it must not be adapted to migrate or clean production ECUSA. The HTTP test hosts explicitly use the disposable connection and disable email workers. These tests do **not** prove real SMTP/inbox delivery; C01 must be completed separately with approved inboxes.

## Release decision

- [ ] Both resources pass the complete website → CRM → recipient email test.
- [ ] Company access, role restrictions, duplicate prevention and final-slot concurrency pass.
- [ ] Failure/review/retry behavior is truthful and bounded.
- [ ] Existing CRM campaign and contact baseline remains intact.
- [ ] Automated checks and production builds pass for the exact commit being released.
- [ ] Deployment uses the intended database/API/site, private settings and correct staging/production download links.
- [ ] Production edge rate limiting, sender health and existing dependency security advisories are reviewed.
- [ ] Actual results, evidence and any accepted limitations are recorded. Untested cases are not marked Pass.

Do not release with unresolved failures involving wrong-company access, wrong recipient/resource/sender, duplicate sends, cap overruns, missing saved requests, leaked credentials or misleading delivery success.

If the pilot fails, disable that company's Website Leads toggle. Preserve requests/history for investigation; do not drop tables or stop unrelated campaigns. Already handed-off emails cannot be recalled.

## Result record

Copy one row per executed case:

| Test ID | Build/commit | Company / request reference | Result | Evidence | Issue / notes |
|---|---|---|---|---|---|
| C01 — Guide | | | Not run | | |
| C01 — Scorecard | | | Not run | | |
| | | | Not run | | |
