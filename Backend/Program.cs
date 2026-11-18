using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text;
using System.Threading.RateLimiting;
using Backend.Data;
using Backend.Hubs;
using Backend.Services;
using Backend.Security;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.AspNetCore.DataProtection;
using Microsoft.AspNetCore.HttpOverrides;
using Microsoft.IdentityModel.Tokens;
using Microsoft.Data.SqlClient;
using Scalar.AspNetCore;

var builder = WebApplication.CreateBuilder(args);
const string releaseMarker = "2026-10-24-campaign-worker-v2";

// Keep local and hosted API logging independent of the Windows Event Log.
// The Event Log provider can require elevated permissions and must never turn
// an otherwise handled request failure into a second 500 response.
builder.Logging.ClearProviders();
builder.Logging.AddConsole();
builder.Logging.AddDebug();

var connectionString = builder.Configuration.GetConnectionString("ECUSA")
    ?? throw new InvalidOperationException("ConnectionStrings:ECUSA is not configured.");
var jwtKey = builder.Configuration["Jwt:Key"]
    ?? throw new InvalidOperationException("Jwt:Key must be configured with user secrets or an environment variable.");
var jwtIssuer = builder.Configuration["Jwt:Issuer"] ?? "ECUSA.Api";
var jwtAudience = builder.Configuration["Jwt:Audience"] ?? "ECUSA.Frontend";

builder.Services.AddSingleton(new SqlConnectionFactory(connectionString));
builder.Services.AddSingleton<DatabaseMigrationRunner>();
builder.Services.AddSingleton<OneTimeCredentialRecovery>();
builder.Services.AddScoped<ControlHubRepository>();
builder.Services.AddScoped<WebsiteLeadsRepository>();
builder.Services.AddHostedService<WebsiteLeadWorker>();
builder.Services.AddScoped<AuthRepository>();
builder.Services.AddScoped<AuthSessionRepository>();
builder.Services.AddScoped<IAuthSessionValidator>(services =>
    services.GetRequiredService<AuthSessionRepository>());
builder.Services.AddScoped<ProspectsRepository>();
builder.Services.AddScoped<NotificationsRepository>();
builder.Services.AddScoped<CampaignsRepository>();
builder.Services.AddScoped<CampaignMessageRepository>();
builder.Services.AddScoped<MailboxTestRepository>();
builder.Services.AddScoped<OffersRepository>();
builder.Services.AddScoped<DndEmailsRepository>();
builder.Services.AddSingleton<UnsubscribeTokenService>();
builder.Services.AddScoped<LiveFeedRepository>();
builder.Services.AddScoped<ActivityLogsRepository>();
builder.Services.AddScoped<WorkspaceUsersRepository>();
builder.Services.AddScoped<TenantAdministrationRepository>();
builder.Services.AddScoped<AgencySettingsRepository>();
builder.Services.AddScoped<IUserDailyProspectLimitReader>(services =>
    services.GetRequiredService<WorkspaceUsersRepository>());
builder.Services.AddScoped<BackgroundServicesRepository>();
builder.Services.AddScoped<ConnectedMailboxRepository>();
builder.Services.AddSingleton<MailboxCredentialProtector>();
builder.Services.AddScoped<MailboxConnectionTester>();
builder.Services.AddScoped<MailboxInboxService>();
builder.Services.AddScoped<InboxRepository>();
builder.Services.AddScoped<InboxDeliveryService>();
builder.Services.AddHostedService<InboxSyncWorker>();
builder.Services.AddHttpClient<MailpoolHealthClient>(client => client.Timeout = TimeSpan.FromSeconds(15));
builder.Services.AddScoped<LeadChatOwnershipRepository>();
builder.Services.AddScoped<ITenantAccessReader, TenantAccessRepository>();
builder.Services.AddScoped<ITenantContextResolver, TenantContextResolver>();
builder.Services.AddScoped<ITenantContextAccessor, TenantContextAccessor>();
builder.Services.AddScoped<BackgroundWebhookDispatcher>();
builder.Services.AddScoped<LeadChatServiceClient>();
builder.Services.AddHttpClient("background-webhooks", client =>
    client.Timeout = TimeSpan.FromSeconds(45));
builder.Services.AddHttpClient("lead-engine", client =>
    client.Timeout = TimeSpan.FromSeconds(
        builder.Configuration.GetValue<int?>("LeadEngine:RequestTimeoutSeconds") ?? 45));
builder.Services.AddSignalR();
builder.Services.AddHostedService<LeadPulseSqlServerListener>();
builder.Services.AddHostedService<CampaignEmailWorker>();
builder.Services.AddHostedService<CampaignMailboxStopWorker>();
builder.Services.AddHostedService<MailboxTestWorker>();
builder.Services.AddSingleton<JwtTokenService>();
builder.Services.AddControllers();
builder.Services.Configure<ForwardedHeadersOptions>(options =>
{
  options.ForwardedHeaders = ForwardedHeaders.XForwardedFor | ForwardedHeaders.XForwardedProto;
  options.KnownIPNetworks.Clear();
  options.KnownProxies.Clear();
});
builder.Services.AddOpenApi(options =>
    options.AddDocumentTransformer<BearerSecuritySchemeTransformer>());
builder.Services.AddCors(options => options.AddPolicy("Frontend", policy => policy
    .WithOrigins(builder.Configuration.GetSection("AllowedOrigins").Get<string[]>() ?? ["http://localhost:4200", "http://localhost:4300"])
    .AllowAnyHeader()
    .AllowAnyMethod()
    .WithExposedHeaders("Retry-After", "X-ECUSA-Release")
    .AllowCredentials()));
builder.Services.AddRateLimiter(options =>
{
  options.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
  options.OnRejected = (context, _) =>
  {
    if (context.Lease.TryGetMetadata(
        System.Threading.RateLimiting.MetadataName.RetryAfter,
        out var retryAfter))
      context.HttpContext.Response.Headers.RetryAfter =
          Math.Max(1,(int)Math.Ceiling(retryAfter.TotalSeconds)).ToString();
    return ValueTask.CompletedTask;
  };
  options.GlobalLimiter = PartitionedRateLimiter.Create<HttpContext, string>(context =>
      RateLimitPartition.GetFixedWindowLimiter(
          context.User.FindFirst("tenant_company_id")?.Value is { } companyId
              ? $"{companyId}:{context.User.FindFirst(System.Security.Claims.ClaimTypes.NameIdentifier)?.Value}"
              : context.Connection.RemoteIpAddress?.ToString() ?? "unknown",
          _ => new FixedWindowRateLimiterOptions
          {
            PermitLimit = 600,
            Window = TimeSpan.FromMinutes(1),
            QueueLimit = 0
          }));
  options.AddPolicy("login", context => RateLimitPartition.GetFixedWindowLimiter(
      context.Connection.RemoteIpAddress?.ToString() ?? "unknown",
      _ => new FixedWindowRateLimiterOptions
      {
        PermitLimit = 10,
        Window = TimeSpan.FromMinutes(1),
        QueueLimit = 0
      }));
  options.AddPolicy("session-refresh", context => RateLimitPartition.GetFixedWindowLimiter(
      context.Connection.RemoteIpAddress?.ToString() ?? "unknown",
      _ => new FixedWindowRateLimiterOptions
      {
        PermitLimit = 120,
        Window = TimeSpan.FromMinutes(1),
        QueueLimit = 0
      }));
  options.AddPolicy("password-setup", context => RateLimitPartition.GetFixedWindowLimiter(
      context.User.FindFirst(ClaimTypes.NameIdentifier)?.Value
          ?? context.Connection.RemoteIpAddress?.ToString()
          ?? "unknown",
      _ => new FixedWindowRateLimiterOptions
      {
        PermitLimit = 10,
        Window = TimeSpan.FromMinutes(1),
        QueueLimit = 0
      }));
  options.AddPolicy("public-unsubscribe", context => RateLimitPartition.GetFixedWindowLimiter(
      context.Connection.RemoteIpAddress?.ToString() ?? "unknown",
      _ => new FixedWindowRateLimiterOptions
      {
        PermitLimit = 5,
        Window = TimeSpan.FromMinutes(1),
        QueueLimit = 0
      }));
});
builder.Services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
    .AddJwtBearer(options =>
    {
      options.TokenValidationParameters = new TokenValidationParameters
      {
        ValidateIssuer = true,
        ValidIssuer = jwtIssuer,
        ValidateAudience = true,
        ValidAudience = jwtAudience,
        ValidateIssuerSigningKey = true,
        IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(jwtKey)),
        ValidateLifetime = true,
        RequireExpirationTime = true,
        ClockSkew = TimeSpan.FromSeconds(30)
      };
      options.Events = new JwtBearerEvents
      {
        OnMessageReceived = context =>
        {
          var accessToken = context.Request.Query["access_token"];
          if (!string.IsNullOrEmpty(accessToken)
                  && context.HttpContext.Request.Path.StartsWithSegments("/hubs/leads"))
            context.Token = accessToken;
          return Task.CompletedTask;
        },
        OnTokenValidated = async context =>
        {
          var sessionValue = context.Principal?.FindFirst(JwtTokenService.SessionIdClaim)?.Value;
          var userValue = context.Principal?.FindFirst(JwtRegisteredClaimNames.Sub)?.Value
              ?? context.Principal?.FindFirst(ClaimTypes.NameIdentifier)?.Value;
          if (!Guid.TryParse(sessionValue, out var sessionId)
              || !Guid.TryParse(userValue, out var userId))
          {
            context.Fail("This session is no longer active.");
            return;
          }
          var sessions = context.HttpContext.RequestServices.GetRequiredService<IAuthSessionValidator>();
          if (!await sessions.IsActiveAsync(sessionId,userId,context.HttpContext.RequestAborted))
            context.Fail("This session is no longer active.");
        }
      };
    });
var dataProtectionKeysPath=builder.Configuration["DataProtection:KeysPath"]
    ?? (builder.Environment.IsProduction()?"/var/lib/ecusa/data-protection-keys":Path.Combine(builder.Environment.ContentRootPath,".data-protection-keys"));
Directory.CreateDirectory(dataProtectionKeysPath);
builder.Services.AddDataProtection()
    .SetApplicationName("ECUSA.Backend")
    .PersistKeysToFileSystem(new DirectoryInfo(dataProtectionKeysPath));
builder.Services.AddAuthorization(options =>
{
  options.AddPolicy("active-session", policy => policy.RequireAssertion(context =>
      !string.Equals(
          context.User.FindFirst("must_change_password")?.Value,
          "true",
          StringComparison.OrdinalIgnoreCase)));
  options.AddPolicy("leadpulse", policy => policy.RequireAssertion(context =>
      !string.Equals(
          context.User.FindFirst("must_change_password")?.Value,
          "true",
          StringComparison.OrdinalIgnoreCase)
      && (context.User.IsInRole("super_admin")
          || context.User.HasClaim("tenant_permission", "prospects.read")
          || context.User.HasClaim("tenant_permission", "live_feed.read")
          || context.User.HasClaim("tenant_permission", "lead_search.jobs.read"))));
  var modulePermissions = new Dictionary<string, string>
  {
    ["live_feed"] = "live_feed.read",
    ["overview"] = "prospects.read",
    ["prospects"] = "prospects.read",
    ["campaigns"] = "prospects.read",
    ["dnd"] = "suppression.read",
    ["offers"] = "offers.read",
    ["offer_approvals"] = "offers.approve",
    ["inbox"] = "lead_search.jobs.read",
    ["scraper"] = "lead_search.jobs.read",
    ["activity_logs"] = "activity_logs.read",
    ["settings"] = "company.settings.read"
  };
  foreach (var (module, permission) in modulePermissions)
  {
    options.AddPolicy($"module:{module}", policy => policy.RequireAssertion(context =>
        !string.Equals(
            context.User.FindFirst("must_change_password")?.Value,
            "true",
            StringComparison.OrdinalIgnoreCase)
        && (context.User.IsInRole("super_admin")
            || (context.User.HasClaim("module", module)
                && context.User.HasClaim("tenant_permission", permission)))));
  }
  static bool HasActiveModule(
      Microsoft.AspNetCore.Authorization.AuthorizationHandlerContext context,
      string module) =>
      !string.Equals(
          context.User.FindFirst("must_change_password")?.Value,
          "true",
          StringComparison.OrdinalIgnoreCase)
      && (context.User.IsInRole("super_admin") || context.User.HasClaim("module", module));

  options.AddPolicy("settings:users", policy => policy.RequireAssertion(context =>
      HasActiveModule(context, "settings_users")));
  options.AddPolicy("settings:account", policy => policy.RequireAssertion(context =>
      HasActiveModule(context, "settings_account")));
  options.AddPolicy("settings:mailboxes", policy => policy.RequireAssertion(context =>
      HasActiveModule(context, "settings_mailboxes")));
  options.AddPolicy("settings:background-services", policy => policy.RequireAssertion(context =>
      HasActiveModule(context, "settings_background_services")));
  options.AddPolicy("mailboxes:read", policy => policy.RequireAssertion(context =>
      HasActiveModule(context, "settings_mailboxes") || HasActiveModule(context, "inbox") || HasActiveModule(context, "campaigns")));
  foreach (var permission in new[]
  {
        "members.manage","prospects.create","prospects.update","suppression.read",
        "live_feed.update","offers.create","offers.update","offers.delete","offers.activate",
        "lead_search.conversations.read","lead_search.jobs.create","lead_search.jobs.cancel","integrations.read",
        "integrations.manage","integrations.dispatch"
    })
    options.AddPolicy(permission, policy => policy.RequireAssertion(context =>
        !string.Equals(context.User.FindFirst("must_change_password")?.Value, "true", StringComparison.OrdinalIgnoreCase)
        && (context.User.IsInRole("super_admin") || context.User.HasClaim("tenant_permission", permission))));
});

var app = builder.Build();
app.Logger.LogInformation(
    "Starting ECUSA backend release {Release}; campaign delivery failures retry without automatically pausing campaigns.",
    releaseMarker);
app.Use(async (context, next) =>
{
  context.Response.Headers["X-ECUSA-Release"] = releaseMarker;
  await next();
});

var mailboxCredentialProtector = app.Services.GetRequiredService<MailboxCredentialProtector>();
if (app.Environment.IsProduction() && !mailboxCredentialProtector.HasDedicatedKey)
    throw new InvalidOperationException(
        "MailboxEncryption:ActiveKeyId and its 256-bit key must be configured in production.");

// Keep every environment on the same schema. Local development must apply the
// same idempotent migrations as deployed environments before serving requests.
await app.Services.GetRequiredService<DatabaseMigrationRunner>()
    .ApplyCampaignMigrationsAsync(CancellationToken.None);
await app.Services.GetRequiredService<OneTimeCredentialRecovery>()
    .ApplyAsync(CancellationToken.None);

app.UseForwardedHeaders();
app.UseCors("Frontend");
app.UseStaticFiles();
app.UseAuthentication();
app.UseMiddleware<TenantContextMiddleware>();
app.UseRateLimiter();
app.UseMiddleware<AgencyAuditMiddleware>();
app.UseAuthorization();
app.MapControllers();
app.MapHub<LeadPulseHub>("/hubs/leads");
app.MapGet("/health", () => Results.Ok(new
{
  status = "healthy",
  release = releaseMarker,
  campaignWorker = "retry-without-auto-pause"
}));
app.MapGet("/", (IWebHostEnvironment environment) =>
    Results.File(
        Path.Combine(environment.WebRootPath, "unsubscribe", "index.html"),
        "text/html; charset=utf-8"));

app.MapOpenApi();
app.MapScalarApiReference("/scalar", options => options
    .WithTitle("Pulse API")
    .WithTheme(ScalarTheme.Moon)
    .AddPreferredSecuritySchemes(["Bearer"]));

app.Run();
