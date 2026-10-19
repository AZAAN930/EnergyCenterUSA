# ECUSA Backend

Independent ASP.NET Core authentication API for the ECUSA frontend.

## Local setup

The backend uses Microsoft SQL Server. The default development connection targets the
local `SQLEXPRESS` instance and the `ECUSA` database with Windows authentication.
Override `ConnectionStrings__ECUSA` in production rather than committing credentials.

## One-time account recovery

If an existing password hash was overwritten, configure these secret runtime variables for one deployment:

```text
AuthRecovery__Enabled=true
AuthRecovery__Identifier=<existing username or email>
AuthRecovery__Password=<new password, at least 12 characters>
AuthRecovery__Ticket=<new random value, at least 16 characters>
```

The ticket is stored only as a SHA-256 hash and can run once. After the deployment log confirms recovery,
remove all four variables and redeploy. Passwords and recovery tickets must never be committed or shared.

Configure the JWT signing key once:

```powershell
$dotnet = Join-Path $env:LOCALAPPDATA 'dotnet\dotnet.exe'
& $dotnet user-secrets set "Jwt:Key" "<a-random-secret-at-least-32-characters>"
```

### Production mailbox encryption

Mailbox credentials use versioned AES-256-GCM encryption. Generate a dedicated key once and
store it in the production deployment's secret manager (never in source control or SQL Server):

```powershell
$key = [byte[]]::new(32)
[Security.Cryptography.RandomNumberGenerator]::Fill($key)
[Convert]::ToBase64String($key)
```

Configure the same values on every backend instance:

```text
MailboxEncryption__ActiveKeyId=2026-10
MailboxEncryption__Keys__2026-10=<base64 key from the secret manager>
```

Keep the active mailbox key unchanged across deployments. During rotation, add a new key and retain every old
`MailboxEncryption__Keys__<id>` value until all saved credentials have been re-encrypted. Mount a persistent volume
at `/var/lib/ecusa/data-protection-keys` (or set `DataProtection__KeysPath`) so legacy protected values survive
container replacement.

Production startup fails safely if an active mailbox key is not configured. To rotate keys without
mailbox downtime, add a new key, change `ActiveKeyId`, and retain every previous key. Credentials
are re-encrypted with the active key when each mailbox is used. Remove an old key only after a
database audit confirms no stored credential references its key ID.

## Run the backend

From the `EnergyCenterUSA\Backend` directory, restore the dependencies and run the API:

```powershell
$dotnet = Join-Path $env:LOCALAPPDATA 'dotnet\dotnet.exe'
& $dotnet restore
& $dotnet run --launch-profile http
```

The API will be available at `http://localhost:5080`. The frontend can be started separately from the `EnergyCenterUSA` directory with `npm start` and will be available at `http://localhost:4200`.

If `dotnet` is already available on your system `PATH`, you can use `dotnet restore` and `dotnet run --launch-profile http` directly.

## Database setup

Run the SQL Server schema on a new, empty `ECUSA` database in SSMS or with `sqlcmd`:

```powershell
sqlcmd -S .\SQLEXPRESS -d ECUSA -E -b -i .\Database\001_sqlserver_full.sql
sqlcmd -S .\SQLEXPRESS -d ECUSA -E -b -i .\Database\005_prospect_idempotency.sql
sqlcmd -S .\SQLEXPRESS -d ECUSA -E -b -i .\Database\006_lead_chat_ownership.sql
sqlcmd -S .\SQLEXPRESS -d ECUSA -E -b -i .\Database\007_prospect_normalized_email.sql
```

Run every command in order. The API expects both the idempotency and normalized-email
columns; omitting `005` or `007` makes prospect creation unavailable or unsafe.

For an existing database, add the Offers module and table once:

```powershell
sqlcmd -S .\SQLEXPRESS -d ECUSA -E -b -i .\Database\002_offers.sql
```

Add the compliance approval workflow to an existing database:

```powershell
sqlcmd -S .\SQLEXPRESS -d ECUSA -E -b -i .\Database\003_offer_approvals.sql
```

The script creates all application schemas, tables, keys, indexes, audit triggers,
and the durable SQL Server event outbox used by SignalR.

Endpoints:

- `POST /api/auth/login` with `{ "identifier": "email-or-username", "password": "..." }`
- `GET /api/auth/me` with `Authorization: Bearer <token>`
- `GET /health`
- `GET /api/prospects?page=1&pageSize=21` (authenticated, paginated; supports exact normalized-email lookup with `searchField=email&search=person@example.com`)
- `POST /api/prospects` (authenticated; SQL Server generates ID, EC display ID, and timestamps)
- `POST /api/internal/prospects/duplicates:lookup` (authenticated `module:prospects`; accepts 1–500 emails and returns one ordered normalized-email result per input with backward-compatible `exists`/`matchedRule` fields plus `matchTypes`, containing `existing_prospect`, `email_suppressed`, both, or neither)
- `PATCH /api/prospects/{id}/status` with any non-empty status, for example `{ "status": "Qualified" }`
- `PATCH /api/prospects/{id}/email-content` with `{ "emailSubject": "...", "emailBody": "..." }` (plain text or HTML)
- `GET /api/activity-logs?page=1&pageSize=25` (authenticated; supports `source`, `eventType`, and `search` filters)
- `POST /api/activity-logs/scraper-run` (authenticated; records scraper start, completion, and failure events)
- `GET /api/background-services` (Super Admin only; returns the configured webhook destinations)
- `PUT /api/background-services` (Super Admin only; updates both webhook destinations)
- `POST /api/background-services/scraper/dispatch` (Scraper module access; proxies a scraper request)
- `POST /api/background-services/send-email/dispatch` (Prospects module access; proxies an email workflow request)
- `GET /api/offers` (Offers module access; lists reusable email offers)
- `POST /api/offers` (Offers module access; creates an email offer)
- `PATCH /api/offers/{id}/status` (Offers module access; activates or deactivates an offer)
- `PUT /api/offers/{id}` (Offers module access; updates an email offer)
- `DELETE /api/offers/{id}` (Offers module access; permanently deletes an offer)
- `GET /api/offer-approvals/pending` (Offer Approvals access; lists offers awaiting compliance)
- `POST /api/offer-approvals/{id}/review` (Offer Approvals access; approves or rejects with a reason)
- `/hubs/leads` (authenticated SignalR hub for module-scoped LeadPulse events)

Interactive API documentation is available at `/scalar`.
The raw OpenAPI document is available at `/openapi/v1.json`.
