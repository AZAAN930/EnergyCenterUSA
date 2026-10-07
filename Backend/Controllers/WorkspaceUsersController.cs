using System.IdentityModel.Tokens.Jwt;
using System.Net.Mail;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using Backend.Contracts;
using Backend.Data;
using Backend.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy = "settings:users")]
[Route("api/users")]
public sealed partial class WorkspaceUsersController(
    WorkspaceUsersRepository repository,
    ITenantContextAccessor tenantAccessor) : ControllerBase
{
  private static readonly string[] AllModules =
      ["live_feed", "prospects", "offers", "offer_approvals", "scraper", "activity_logs", "settings",
       "settings_account", "settings_users", "settings_mailboxes", "settings_background_services"];
  private static readonly HashSet<string> AllowedRoles =
      ["company_admin", "manager"];
  private static readonly HashSet<string> AllowedModules = new(AllModules);

  [HttpGet]
  [ProducesResponseType<IReadOnlyList<WorkspaceUserResponse>>(StatusCodes.Status200OK)]
  [ProducesResponseType(StatusCodes.Status401Unauthorized)]
  [ProducesResponseType(StatusCodes.Status403Forbidden)]
  public async Task<ActionResult<IReadOnlyList<WorkspaceUserResponse>>> GetAll(
      CancellationToken cancellationToken)
  {
    var users = await repository.GetAllAsync(cancellationToken);
    return Ok(users);
  }

  [HttpPost]
  [ProducesResponseType<CreatedWorkspaceUserResponse>(StatusCodes.Status201Created)]
  [ProducesResponseType(StatusCodes.Status400BadRequest)]
  [ProducesResponseType(StatusCodes.Status401Unauthorized)]
  [ProducesResponseType(StatusCodes.Status403Forbidden)]
  [ProducesResponseType(StatusCodes.Status409Conflict)]
  public async Task<ActionResult<CreatedWorkspaceUserResponse>> Create(
      CreateWorkspaceUserRequest request,
      CancellationToken cancellationToken)
  {
    if (!TryCurrentUserId(out var actorId)) return Unauthorized();
    var validationError = Validate(
        request.Email,
        request.Username,
        request.FullName,
        request.Role,
        request.DailyProspectLimit,
        request.Modules);
    if (validationError is not null) return BadRequest(new { message = validationError });

    var normalizedRole = request.Role.Trim().ToLowerInvariant();
    if (normalizedRole == "company_admin" && !CanAssignAdmin())
      return Forbid();
    var normalizedRequest = request with
    {
      Email = request.Email.Trim().ToLowerInvariant(),
      Username = request.Username.Trim(),
      FullName = request.FullName.Trim(),
      Role = normalizedRole,
      Modules = NormalizeModules(normalizedRole, request.Modules)
    };
    var temporaryPassword = GenerateTemporaryPassword();
    try
    {
      var user = await repository.CreateAsync(
          normalizedRequest,
          temporaryPassword,
          actorId,
          cancellationToken);
      return StatusCode(
          StatusCodes.Status201Created,
          new CreatedWorkspaceUserResponse(user, temporaryPassword));
    }
    catch (SqlException exception) when (exception.Number is 2601 or 2627)
    {
      var field = exception.Message.Contains("email", StringComparison.OrdinalIgnoreCase)
          ? "email"
          : "username";
      return Conflict(new { message = $"A user with this {field} already exists." });
    }
  }

  [HttpPatch("{id:guid}")]
  [ProducesResponseType<WorkspaceUserResponse>(StatusCodes.Status200OK)]
  [ProducesResponseType(StatusCodes.Status400BadRequest)]
  [ProducesResponseType(StatusCodes.Status401Unauthorized)]
  [ProducesResponseType(StatusCodes.Status403Forbidden)]
  [ProducesResponseType(StatusCodes.Status404NotFound)]
  public async Task<ActionResult<WorkspaceUserResponse>> Update(
      Guid id,
      UpdateWorkspaceUserRequest request,
      CancellationToken cancellationToken)
  {
    if (!TryCurrentUserId(out var actorId)) return Unauthorized();
    var validationError = ValidateRoleAndModules(
        request.Role,
        request.DailyProspectLimit,
        request.Modules);
    if (validationError is not null) return BadRequest(new { message = validationError });

    var normalizedRole = request.Role.Trim().ToLowerInvariant();
    if (normalizedRole == "company_admin" && !CanAssignAdmin())
      return Forbid();
    if (id == actorId && (!request.IsActive || normalizedRole != "company_admin"))
    {
      return BadRequest(new
      {
        message = "You cannot suspend your own account or remove your own Company Admin role."
      });
    }

    var normalizedRequest = request with
    {
      Role = normalizedRole,
      Modules = NormalizeModules(normalizedRole, request.Modules)
    };
    var user = await repository.UpdateAsync(id, normalizedRequest, actorId, cancellationToken);
    return user is null
        ? NotFound(new { message = "User was not found." })
        : Ok(user);
  }

  [HttpPost("{id:guid}/reset-password")]
  [ProducesResponseType<ResetWorkspaceUserPasswordResponse>(StatusCodes.Status200OK)]
  [ProducesResponseType(StatusCodes.Status401Unauthorized)]
  [ProducesResponseType(StatusCodes.Status403Forbidden)]
  [ProducesResponseType(StatusCodes.Status404NotFound)]
  public async Task<ActionResult<ResetWorkspaceUserPasswordResponse>> ResetPassword(
      Guid id,
      CancellationToken cancellationToken)
  {
    var temporaryPassword = GenerateTemporaryPassword();
    var updated = await repository.ResetPasswordAsync(id, temporaryPassword, cancellationToken);
    return updated
        ? Ok(new ResetWorkspaceUserPasswordResponse(temporaryPassword))
        : NotFound(new { message = "User was not found." });
  }

  private bool TryCurrentUserId(out Guid userId)
  {
    var idValue = User.FindFirstValue(JwtRegisteredClaimNames.Sub)
        ?? User.FindFirstValue(ClaimTypes.NameIdentifier);
    return Guid.TryParse(idValue, out userId);
  }

  private bool CanAssignAdmin()
  {
    var tenant = tenantAccessor.RequireCurrent();
    return tenant.IsSuperAdmin || tenant.CompanyRole == "company_admin";
  }

  private static string? Validate(
      string email,
      string username,
      string fullName,
      string role,
      int? dailyProspectLimit,
      string[]? modules)
  {
    if (string.IsNullOrWhiteSpace(email) || email.Trim().Length > 320
        || !MailAddress.TryCreate(email.Trim(), out _))
      return "Enter a valid email address.";
    if (string.IsNullOrWhiteSpace(username) || !UsernamePattern().IsMatch(username.Trim()))
      return "Username must be 3-100 characters and use letters, numbers, dots, hyphens, or underscores.";
    if (string.IsNullOrWhiteSpace(fullName) || fullName.Trim().Length > 200)
      return "Full name is required and cannot exceed 200 characters.";
    return ValidateRoleAndModules(role, dailyProspectLimit, modules);
  }

  private static string? ValidateRoleAndModules(
      string role,
      int? dailyProspectLimit,
      string[]? modules)
  {
    var normalizedRole = role?.Trim().ToLowerInvariant();
    if (string.IsNullOrEmpty(normalizedRole) || !AllowedRoles.Contains(normalizedRole))
      return "Select a valid user role.";
    if (modules is null || modules.Any(module => !AllowedModules.Contains(module)))
      return "One or more module permissions are invalid.";
    if (normalizedRole == "manager" && modules.Any(module =>
        module is "activity_logs" or "settings_mailboxes" or "settings_background_services"))
      return "Activity Logs, Connected Mailboxes, and Background Services are Admin-only.";
    var settingsChildren = modules.Where(module => module.StartsWith("settings_", StringComparison.Ordinal));
    if (settingsChildren.Any() && !modules.Contains("settings", StringComparer.Ordinal))
      return "Select Settings when assigning a Settings submodule.";
    if (normalizedRole != "super_admin" && modules.Length == 0)
      return "Select at least one module permission.";
    if (dailyProspectLimit is <= 0 or > 100000)
      return "Daily prospect limit must be between 1 and 100,000, or blank for unlimited.";
    return null;
  }

  private static string[] NormalizeModules(string role, string[] modules) =>
      role == "company_admin"
          ? AllModules
          : modules.Distinct(StringComparer.Ordinal).ToArray();

  private static string GenerateTemporaryPassword()
  {
    const string upper = "ABCDEFGHJKLMNPQRSTUVWXYZ";
    const string lower = "abcdefghijkmnopqrstuvwxyz";
    const string digits = "23456789";
    const string symbols = "!@#$%";
    const string all = upper + lower + digits + symbols;
    var password = new char[16];
    password[0] = upper[RandomNumberGenerator.GetInt32(upper.Length)];
    password[1] = lower[RandomNumberGenerator.GetInt32(lower.Length)];
    password[2] = digits[RandomNumberGenerator.GetInt32(digits.Length)];
    password[3] = symbols[RandomNumberGenerator.GetInt32(symbols.Length)];
    for (var index = 4; index < password.Length; index++)
      password[index] = all[RandomNumberGenerator.GetInt32(all.Length)];
    for (var index = password.Length - 1; index > 0; index--)
    {
      var target = RandomNumberGenerator.GetInt32(index + 1);
      (password[index], password[target]) = (password[target], password[index]);
    }
    return new string(password);
  }

  [GeneratedRegex("^[A-Za-z][A-Za-z0-9._-]{2,99}$")]
  private static partial Regex UsernamePattern();
}
