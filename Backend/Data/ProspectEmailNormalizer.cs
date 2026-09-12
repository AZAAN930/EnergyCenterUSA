using System.Globalization;

namespace Backend.Data;

public static class ProspectEmailNormalizer
{
    private const int MaximumEmailLength = 320;
    private const int MaximumMailboxLength = 64;
    private const int MaximumDomainLength = 253;
    private static readonly IdnMapping Idn = new() { UseStd3AsciiRules = true };

    public static string? Normalize(string? email)
    {
        if (string.IsNullOrWhiteSpace(email)) return null;

        var value = email.Trim();
        var at = value.IndexOf('@');
        if (at <= 0 || at != value.LastIndexOf('@') || at == value.Length - 1)
            throw new FormatException("Enter a valid email address.");

        var mailbox = value[..at];
        var domain = value[(at + 1)..]
            .Replace('\u3002', '.')
            .Replace('\uff0e', '.')
            .Replace('\uff61', '.');

        if (mailbox.Length > MaximumMailboxLength
            || mailbox[0] == '.'
            || mailbox[^1] == '.'
            || mailbox.Contains("..", StringComparison.Ordinal)
            || mailbox.Any(character => !IsMailboxCharacter(character)))
            throw new FormatException("Enter a valid email address.");

        string asciiDomain;
        try
        {
            asciiDomain = Idn.GetAscii(domain).ToLowerInvariant();
        }
        catch (ArgumentException)
        {
            throw new FormatException("Enter a valid email address.");
        }

        if (asciiDomain.Length is 0 or > MaximumDomainLength
            || asciiDomain.Split('.').Any(label =>
                label.Length is 0 or > 63
                || label[0] == '-'
                || label[^1] == '-'))
            throw new FormatException("Enter a valid email address.");

        var normalized = $"{mailbox.ToLowerInvariant()}@{asciiDomain}";
        if (normalized.Length > MaximumEmailLength)
            throw new FormatException("Enter a valid email address.");

        return normalized;
    }

    private static bool IsMailboxCharacter(char character) =>
        char.IsAsciiLetterOrDigit(character)
        || character is '!' or '#' or '$' or '%' or '&' or '\'' or '*'
            or '+' or '-' or '/' or '=' or '?' or '^' or '_' or '`'
            or '{' or '|' or '}' or '~' or '.';
}
