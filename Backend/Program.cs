using System.Text;
using System.Threading.RateLimiting;
using Backend.Data;
using Backend.Hubs;
using Backend.Services;
using Backend.Security;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.AspNetCore.HttpOverrides;
using Microsoft.IdentityModel.Tokens;
using Microsoft.Data.SqlClient;
using Scalar.AspNetCore;

var builder = WebApplication.CreateBuilder(args);

var connectionString = builder.Configuration.GetConnectionString("ECUSA")
    ?? throw new InvalidOperationException("ConnectionStrings:ECUSA is not configured.");
var jwtKey = builder.Configuration["Jwt:Key"]
    ?? throw new InvalidOperationException("Jwt:Key must be configured with user secrets or an environment variable.");
var jwtIssuer = builder.Configuration["Jwt:Issuer"] ?? "ECUSA.Api";
var jwtAudience = builder.Configuration["Jwt:Audience"] ?? "ECUSA.Frontend";

builder.Services.AddSingleton(new SqlConnectionFactory(connectionString));
builder.Services.AddScoped<AuthRepository>();
builder.Services.AddScoped<ProspectsRepository>();
builder.Services.AddScoped<OffersRepository>();
builder.Services.AddScoped<DndEmailsRepository>();
builder.Services.AddScoped<LiveFeedRepository>();
builder.Services.AddScoped<ActivityLogsRepository>();
builder.Services.AddScoped<WorkspaceUsersRepository>();
builder.Services.AddScoped<IUserDailyProspectLimitReader>(services =>
    services.GetRequiredService<WorkspaceUsersRepository>());
builder.Services.AddScoped<BackgroundServicesRepository>();
builder.Services.AddScoped<LeadChatOwnershipRepository>();
builder.Services.AddScoped<BackgroundWebhookDispatcher>();
builder.Services.AddScoped<LeadChatServiceClient>();
builder.Services.AddHttpClient("background-webhooks", client =>
    client.Timeout = TimeSpan.FromSeconds(45));
builder.Services.AddHttpClient("lead-engine", client =>
    client.Timeout = TimeSpan.FromSeconds(
        builder.Configuration.GetValue<int?>("LeadEngine:RequestTimeoutSeconds") ?? 45));
builder.Services.AddSignalR();
builder.Services.AddHostedService<LeadPulseSqlServerListener>();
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
    .WithOrigins(builder.Configuration.GetSection("AllowedOrigins").Get<string[]>() ?? ["http://localhost:4200"])
    .AllowAnyHeader()
    .AllowAnyMethod()
    .AllowCredentials()));
builder.Services.AddRateLimiter(options =>
{
    options.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    options.AddPolicy("login", context => RateLimitPartition.GetFixedWindowLimiter(
        context.Connection.RemoteIpAddress?.ToString() ?? "unknown",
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
            RequireExpirationTime = false,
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
            }
        };
    });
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
            || context.User.HasClaim("module", "prospects")
            || context.User.HasClaim("module", "live_feed")
            || context.User.HasClaim("module", "scraper"))));
    foreach (var module in new[] { "live_feed", "prospects", "offers", "offer_approvals", "scraper", "activity_logs", "settings" })
    {
        options.AddPolicy($"module:{module}", policy => policy.RequireAssertion(context =>
            !string.Equals(
                context.User.FindFirst("must_change_password")?.Value,
                "true",
                StringComparison.OrdinalIgnoreCase)
            && (context.User.IsInRole("super_admin") || context.User.HasClaim("module", module))));
    }
});

var app = builder.Build();

app.UseForwardedHeaders();
app.UseCors("Frontend");
app.UseRateLimiter();
app.UseStaticFiles();
app.UseAuthentication();
app.UseAuthorization();
app.MapControllers();
app.MapHub<LeadPulseHub>("/hubs/leads");
app.MapGet("/health", () => Results.Ok(new { status = "healthy" }));
app.MapGet("/", (IWebHostEnvironment environment) =>
    Results.File(
        Path.Combine(environment.WebRootPath, "unsubscribe", "index.html"),
        "text/html; charset=utf-8"));

app.MapOpenApi();
app.MapScalarApiReference("/scalar", options => options
    .WithTitle("ECUSA API")
    .WithTheme(ScalarTheme.Moon)
    .AddPreferredSecuritySchemes(["Bearer"]));

app.Run();
