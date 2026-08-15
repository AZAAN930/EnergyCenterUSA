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

Endpoints:

- `POST /api/auth/login` with `{ "identifier": "email-or-username", "password": "..." }`
- `GET /api/auth/me` with `Authorization: Bearer <token>`
- `GET /health`
- `GET /api/prospects?page=1&pageSize=21` (authenticated, paginated; includes `emailSubject` and `emailBody`)
- `POST /api/prospects` (authenticated; PostgreSQL generates ID, EC display ID, and timestamps)
- `PATCH /api/prospects/{id}/status` with any non-empty status, for example `{ "status": "Qualified" }`
- `PATCH /api/prospects/{id}/email-content` with `{ "emailSubject": "...", "emailBody": "..." }` (plain text or HTML)

Interactive API documentation is available at `/scalar`.
The raw OpenAPI document is available at `/openapi/v1.json`.
