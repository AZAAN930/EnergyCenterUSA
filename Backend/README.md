# ECUSA Backend

Independent ASP.NET Core authentication API for the ECUSA frontend.

## Local setup

The PostgreSQL password is not stored in this project. Npgsql reads the existing Windows PostgreSQL passfile at `%APPDATA%\postgresql\pgpass.conf`.

Configure the JWT signing key once:

```powershell
$dotnet = Join-Path $env:LOCALAPPDATA 'dotnet\dotnet.exe'
& $dotnet user-secrets set "Jwt:Key" "<a-random-secret-at-least-32-characters>"
```

## Run the backend

From the `EnergyCenterUSA\Backend` directory, restore the dependencies and run the API:

```powershell
$dotnet = Join-Path $env:LOCALAPPDATA 'dotnet\dotnet.exe'
& $dotnet restore
& $dotnet run --launch-profile http
```

The API will be available at `http://localhost:5080`. The frontend can be started separately from the `EnergyCenterUSA` directory with `npm start` and will be available at `http://localhost:4200`.

If `dotnet` is already available on your system `PATH`, you can use `dotnet restore` and `dotnet run --launch-profile http` directly.

## Database audit setup

Apply the idempotent activity-log migration when setting up a new database:

```powershell
& 'C:\Program Files\PostgreSQL\18\bin\psql.exe' -X -h 144.217.164.102 -p 5432 -U ecusa_mcp -d ECUSA -v ON_ERROR_STOP=1 -f '.\Database\001_activity_logs.sql'
```

The migration creates the durable activity log, adds Prospects and Live Feed audit triggers, and backfills existing creation records. It has already been applied to the configured ECUSA database.

Apply the background-service migration before using configurable webhook delivery:

```powershell
& 'C:\Program Files\PostgreSQL\18\bin\psql.exe' -X -h 144.217.164.102 -p 5432 -U ecusa_mcp -d ECUSA -v ON_ERROR_STOP=1 -f '.\Database\004_background_services.sql'
```

Apply the LeadPulse migration to enable committed PostgreSQL prospect and Live Feed
notifications for SignalR:

```powershell
& 'C:\Program Files\PostgreSQL\18\bin\psql.exe' -X -h 144.217.164.102 -p 5432 -U ecusa_mcp -d ECUSA -v ON_ERROR_STOP=1 -f '.\Database\005_leadpulse_signalr.sql'
```

Endpoints:

- `POST /api/auth/login` with `{ "identifier": "email-or-username", "password": "..." }`
- `GET /api/auth/me` with `Authorization: Bearer <token>`
- `GET /health`
- `GET /api/prospects?page=1&pageSize=21` (authenticated, paginated; includes `emailSubject` and `emailBody`)
- `POST /api/prospects` (authenticated; PostgreSQL generates ID, EC display ID, and timestamps)
- `PATCH /api/prospects/{id}/status` with any non-empty status, for example `{ "status": "Qualified" }`
- `PATCH /api/prospects/{id}/email-content` with `{ "emailSubject": "...", "emailBody": "..." }` (plain text or HTML)
- `GET /api/activity-logs?page=1&pageSize=25` (authenticated; supports `source`, `eventType`, and `search` filters)
- `POST /api/activity-logs/scraper-run` (authenticated; records scraper start, completion, and failure events)
- `GET /api/background-services` (Super Admin only; returns the configured webhook destinations)
- `PUT /api/background-services` (Super Admin only; updates both webhook destinations)
- `POST /api/background-services/scraper/dispatch` (Scraper module access; proxies a scraper request)
- `POST /api/background-services/send-email/dispatch` (Prospects module access; proxies an email workflow request)
- `/hubs/leads` (authenticated SignalR hub for module-scoped LeadPulse events)

Interactive API documentation is available at `/scalar`.
The raw OpenAPI document is available at `/openapi/v1.json`.
