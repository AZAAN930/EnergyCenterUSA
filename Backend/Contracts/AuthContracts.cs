namespace Backend.Contracts;

public sealed record LoginRequest(string Identifier, string Password);
public sealed record UserResponse(Guid Id, string Email, string Username, string FullName, string[] Roles, bool MustChangePassword);
public sealed record LoginResponse(string AccessToken, DateTimeOffset ExpiresAt, UserResponse User);
