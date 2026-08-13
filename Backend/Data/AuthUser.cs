namespace Backend.Data;

public sealed record AuthUser(
    Guid Id,
    string Email,
    string Username,
    string FullName,
    string[] Roles,
    bool MustChangePassword);
