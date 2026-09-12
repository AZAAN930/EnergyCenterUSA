using Backend.Data;

namespace Backend.Tests;

public sealed class ProspectEmailNormalizerTests
{
    [Theory]
    [InlineData(" Sales@EXAMPLE.com ", "sales@example.com")]
    [InlineData("info@bücher.de", "info@xn--bcher-kva.de")]
    [InlineData("first.last+tag@example.com", "first.last+tag@example.com")]
    [InlineData("idempotency-test@example.com", "idempotency-test@example.com")]
    [InlineData("phase10-delivery-smoke+997a480c38534a1e8452a514d2717dd4@example.com", "phase10-delivery-smoke+997a480c38534a1e8452a514d2717dd4@example.com")]
    public void Normalize_returns_the_canonical_email(string input, string expected) =>
        Assert.Equal(expected, ProspectEmailNormalizer.Normalize(input));

    [Theory]
    [InlineData("not-an-email")]
    [InlineData("two@@example.com")]
    [InlineData(".leading-dot@example.com")]
    [InlineData("double..dot@example.com")]
    public void Normalize_rejects_invalid_input(string input) =>
        Assert.Throws<FormatException>(() => ProspectEmailNormalizer.Normalize(input));

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    public void Normalize_returns_null_for_an_empty_optional_email(string? input) =>
        Assert.Null(ProspectEmailNormalizer.Normalize(input));

    [Fact]
    public void Duplicate_classifier_requires_the_exact_index_and_unique_error_number()
    {
        const string duplicateMessage =
            "Cannot insert duplicate key row with unique index 'UX_prospects_normalized_email'.";

        Assert.True(ProspectsRepository.IsNormalizedEmailConflict(2601, duplicateMessage));
        Assert.True(ProspectsRepository.IsNormalizedEmailConflict(2627, duplicateMessage));
        Assert.False(ProspectsRepository.IsNormalizedEmailConflict(1205, duplicateMessage));
        Assert.False(ProspectsRepository.IsNormalizedEmailConflict(
            2601,
            "Cannot insert duplicate key row with unique index 'UX_an_unrelated_index'."));
    }
}
