namespace Backend.Contracts;

public sealed record ProspectDuplicateLookupRequest(IReadOnlyList<string>? Emails);

public sealed record ProspectDuplicateLookupMatch(
    string NormalizedEmail,
    bool Exists,
    string MatchedRule,
    IReadOnlyList<string> MatchTypes);

public sealed record ProspectDuplicateLookupResponse(
    IReadOnlyList<ProspectDuplicateLookupMatch> Matches);
