namespace Backend.Contracts;

public sealed record WorkspaceUserResponse(
    Guid Id,
    string Email,
    string Username,
    string FullName,
    string[] Roles,
    string[] Modules,
    bool IsActive,
    bool IsLocked,
    bool MustChangePassword,
    int? DailyProspectLimit,
    DateTimeOffset CreatedAt,
    DateTimeOffset? LastLoginAt);

public sealed record CreateWorkspaceUserRequest(
    string Email,
    string Username,
    string FullName,
    string Role,
    bool IsActive,
    int? DailyProspectLimit,
    string[] Modules);

public sealed record UpdateWorkspaceUserRequest(
    string Role,
    bool IsActive,
    int? DailyProspectLimit,
    string[] Modules);

public sealed record CreatedWorkspaceUserResponse(
    WorkspaceUserResponse User,
    string TemporaryPassword);

public sealed record ResetWorkspaceUserPasswordResponse(string TemporaryPassword);
