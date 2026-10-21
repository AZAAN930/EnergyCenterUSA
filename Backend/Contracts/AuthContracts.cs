namespace Backend.Contracts;

public sealed record LoginRequest(string Identifier, string Password, bool RememberMe = false);
public sealed record ChangePasswordRequest(string CurrentPassword, string NewPassword);
public sealed record CompleteTemporaryPasswordRequest(string NewPassword);
public sealed record UserResponse(
    Guid Id,
    string Email,
    string Username,
    string FullName,
    string[] Roles,
    string[] Modules,
    bool MustChangePassword);
public sealed record LoginResponse(string AccessToken, DateTimeOffset? ExpiresAt, UserResponse User);
