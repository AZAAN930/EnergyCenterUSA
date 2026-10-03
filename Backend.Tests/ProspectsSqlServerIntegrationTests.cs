using System.Security.Claims;
using System.Text.Json;
using Backend.Contracts;
using Backend.Controllers;
using Backend.Data;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.Extensions.Logging.Abstractions;

namespace Backend.Tests;

public sealed class ProspectsSqlServerIntegrationTests
{
    private readonly string _connectionString =
        Environment.GetEnvironmentVariable(SqlServerFactAttribute.ConnectionStringEnvironmentVariable) ?? string.Empty;

    [SqlServerFact]
    public async Task Internal_duplicate_lookup_returns_one_ordered_match_per_requested_email()
    {
        await VerifyDisposableMigratedDatabase();
        var repository = Repository();
        var suffix = Guid.NewGuid().ToString("N");
        var existingEmail = $"batch+{suffix}@example.com";
        var missingEmail = $"missing+{suffix}@example.com";
        var key = $"test-duplicates-lookup-{suffix}";

        try
        {
            await repository.CreateAsync(
                new CreateProspectRequest("Duplicate lookup test", "Test", Email: existingEmail),
                "Automated test",
                key,
                CancellationToken.None);
            var controller = new InternalProspectDuplicatesController(repository);

            var action = await controller.Lookup(
                new ProspectDuplicateLookupRequest([
                    existingEmail.ToUpperInvariant(),
                    missingEmail,
                    existingEmail
                ]),
                CancellationToken.None);
            var ok = Assert.IsType<OkObjectResult>(action.Result);
            var response = Assert.IsType<ProspectDuplicateLookupResponse>(ok.Value);

            Assert.Equal(3, response.Matches.Count);
            Assert.Collection(
                response.Matches,
                match => AssertMatch(match, existingEmail, true),
                match => AssertMatch(match, missingEmail, false),
                match => AssertMatch(match, existingEmail, true));
        }
        finally
        {
            await DeleteTestRows(key);
        }
    }

    [SqlServerFact]
    public async Task Duplicate_lookup_distinguishes_prospect_suppression_both_and_resubscribed_matches()
    {
        await VerifyDisposableMigratedDatabase();
        var repository = Repository();
        var suffix = Guid.NewGuid().ToString("N");
        var prospectOnly = $"prospect-only+{suffix}@example.com";
        var suppressedOnly = $"suppressed-only+{suffix}@example.com";
        var both = $"both+{suffix}@example.com";
        var resubscribed = $"resubscribed+{suffix}@example.com";
        var missing = $"missing-mixed+{suffix}@example.com";
        var keys = new[] { $"test-match-prospect-{suffix}", $"test-match-both-{suffix}" };

        try
        {
            await repository.CreateAsync(new("Prospect only", "Test", Email: prospectOnly), "Automated test", keys[0], CancellationToken.None);
            await repository.CreateAsync(new("Both", "Test", Email: both), "Automated test", keys[1], CancellationToken.None);
            await InsertSuppression(suppressedOnly);
            await InsertSuppression(both);
            await InsertSuppression(resubscribed, resubscribed: true);

            var action = await new InternalProspectDuplicatesController(repository).Lookup(
                new([prospectOnly.ToUpperInvariant(), suppressedOnly.ToUpperInvariant(), both, resubscribed, missing]),
                CancellationToken.None);
            var response = Assert.IsType<ProspectDuplicateLookupResponse>(Assert.IsType<OkObjectResult>(action.Result).Value);

            Assert.Equal(["existing_prospect"], response.Matches[0].MatchTypes);
            Assert.Equal(["email_suppressed"], response.Matches[1].MatchTypes);
            Assert.Equal(["existing_prospect", "email_suppressed"], response.Matches[2].MatchTypes);
            Assert.Empty(response.Matches[3].MatchTypes);
            Assert.Empty(response.Matches[4].MatchTypes);
            Assert.True(response.Matches[0].Exists);
            Assert.False(response.Matches[1].Exists);
        }
        finally
        {
            await DeleteSuppressions(suppressedOnly, both, resubscribed);
            await DeleteTestRows(keys);
        }
    }

    [SqlServerFact]
    public async Task POST_rechecks_DND_after_lookup_and_rejects_active_suppression()
    {
        await VerifyDisposableMigratedDatabase();
        var repository = Repository();
        var suffix = Guid.NewGuid().ToString("N");
        var email = $"dnd-race+{suffix}@example.com";
        var key = $"test-dnd-race-{suffix}";
        try
        {
            var before = await repository.GetNormalizedEmailMatchesAsync([email], CancellationToken.None);
            Assert.DoesNotContain(email, before.SuppressedEmails);
            await InsertSuppression(email);

            var result = await Controller(repository, key).Create(Request(email.ToUpperInvariant()), CancellationToken.None);
            var conflict = Assert.IsType<ConflictObjectResult>(result.Result);
            using var json = JsonDocument.Parse(JsonSerializer.Serialize(conflict.Value));
            Assert.Equal("email_suppressed", json.RootElement.GetProperty("code").GetString());
            Assert.Equal(email, json.RootElement.GetProperty("normalizedEmail").GetString());
            Assert.Equal(0, await CountByNormalizedEmail(email));
        }
        finally
        {
            await DeleteSuppressions(email);
            await DeleteTestRows(key);
        }
    }

    [SqlServerFact]
    public async Task Exact_email_GET_normalizes_and_returns_only_the_matching_prospect()
    {
        await VerifyDisposableMigratedDatabase();
        var repository = Repository();
        var suffix = Guid.NewGuid().ToString("N");
        var email = $"info+{suffix}@bücher.de";
        var normalizedEmail = $"info+{suffix}@xn--bcher-kva.de";
        var key = $"test-email-get-{suffix}";

        try
        {
            var created = await repository.CreateAsync(
                new CreateProspectRequest("Email lookup test", "Test", Email: email),
                "Automated test",
                key,
                CancellationToken.None);

            var action = await Controller(repository).GetPage(
                searchField: "email",
                search: $" INFO+{suffix}@BÜCHER.DE ");
            var ok = Assert.IsType<OkObjectResult>(action.Result);
            var page = Assert.IsType<ProspectsPageResponse>(ok.Value);

            Assert.Single(page.Items);
            Assert.Equal(created.Prospect.Id, page.Items[0].Id);
            Assert.Equal(normalizedEmail, page.Items[0].Email);
        }
        finally
        {
            await DeleteTestRows(key);
        }
    }

    [SqlServerFact]
    public async Task Concurrent_POSTs_with_different_keys_return_one_created_and_one_conflict()
    {
        await VerifyDisposableMigratedDatabase();
        var repository = Repository();
        var suffix = Guid.NewGuid().ToString("N");
        var email = $"race+{suffix}@example.com";
        var firstKey = $"test-email-race-a-{suffix}";
        var secondKey = $"test-email-race-b-{suffix}";

        try
        {
            var results = await Task.WhenAll(
                Controller(repository, firstKey).Create(Request(email), CancellationToken.None),
                Controller(repository, secondKey).Create(Request(email.ToUpperInvariant()), CancellationToken.None));

            var statuses = results.Select(StatusCode).Order().ToArray();
            Assert.Equal([StatusCodes.Status201Created, StatusCodes.Status409Conflict], statuses);
            Assert.Equal(1, await CountByNormalizedEmail(email));

            var conflict = Assert.IsType<ConflictObjectResult>(
                results.Single(result => StatusCode(result) == StatusCodes.Status409Conflict).Result);
            using var json = JsonDocument.Parse(JsonSerializer.Serialize(conflict.Value));
            Assert.Equal("prospect_email_already_exists", json.RootElement.GetProperty("code").GetString());
            Assert.Equal(email, json.RootElement.GetProperty("normalizedEmail").GetString());
        }
        finally
        {
            await DeleteTestRows(firstKey, secondKey);
        }
    }

    [SqlServerFact]
    public async Task Concurrent_POSTs_with_the_same_key_replay_one_result()
    {
        await VerifyDisposableMigratedDatabase();
        var repository = Repository();
        var suffix = Guid.NewGuid().ToString("N");
        var email = $"same-key+{suffix}@example.com";
        var key = $"test-same-key-{suffix}";

        try
        {
            var results = await Task.WhenAll(
                Controller(repository, key).Create(Request(email), CancellationToken.None),
                Controller(repository, key).Create(Request(email), CancellationToken.None));

            var statuses = results.Select(StatusCode).Order().ToArray();
            Assert.Equal([StatusCodes.Status200OK, StatusCodes.Status201Created], statuses);
            Assert.Single(results.Select(Prospect).Select(prospect => prospect.Id).Distinct());
            Assert.Equal(1, await CountByNormalizedEmail(email));
        }
        finally
        {
            await DeleteTestRows(key);
        }
    }

    [SqlServerFact]
    public async Task Retry_after_a_committed_response_is_lost_does_not_create_another_row()
    {
        await VerifyDisposableMigratedDatabase();
        var repository = Repository();
        var suffix = Guid.NewGuid().ToString("N");
        var email = $"lost-response+{suffix}@example.com";
        var key = $"test-lost-response-{suffix}";

        try
        {
            var committedResult = await Controller(repository, key).Create(Request(email), CancellationToken.None);
            Assert.Equal(StatusCodes.Status201Created, StatusCode(committedResult));

            // Discard committedResult to model a response that never reached the caller.
            var replay = await Controller(repository, key).Create(Request(email), CancellationToken.None);

            Assert.Equal(StatusCodes.Status200OK, StatusCode(replay));
            Assert.Equal(Prospect(committedResult).Id, Prospect(replay).Id);
            Assert.Equal(1, await CountByNormalizedEmail(email));
        }
        finally
        {
            await DeleteTestRows(key);
        }
    }

    [SqlServerFact]
    public async Task Unrelated_SQL_failures_are_not_returned_as_duplicate_email_conflicts()
    {
        await VerifyDisposableMigratedDatabase();
        var repository = Repository();
        var suffix = Guid.NewGuid().ToString("N");
        var key = $"test-unrelated-sql-{suffix}";
        var request = new CreateProspectRequest(
            "Unrelated SQL failure test",
            "Test",
            Email: $"sql-failure+{suffix}@example.com",
            Status: new string('x', 101));

        try
        {
            await Assert.ThrowsAsync<SqlException>(() =>
                Controller(repository, key).Create(request, CancellationToken.None));
        }
        finally
        {
            await DeleteTestRows(key);
        }
    }

    private ProspectsRepository Repository() =>
        new(new SqlConnectionFactory(_connectionString), NullLogger<ProspectsRepository>.Instance,Tenant());

    private TestTenantContext Tenant()
    {
        using var connection=new SqlConnection(_connectionString);
        connection.Open();
        using var command=new SqlCommand("SELECT TOP (1) cm.company_id,cm.user_id FROM auth.company_memberships cm WHERE cm.status='active' ORDER BY cm.created_at",connection);
        using var reader=command.ExecuteReader();
        Assert.True(reader.Read());
        return new TestTenantContext(reader.GetGuid(0),reader.GetGuid(1));
    }

    private static CreateProspectRequest Request(string email) =>
        new("Concurrency test", "Test", Email: email);

    private static ProspectsController Controller(ProspectsRepository repository, string? idempotencyKey = null)
    {
        var identity = new ClaimsIdentity([new Claim("name", "Automated test")], "Test");
        var context = new DefaultHttpContext { User = new ClaimsPrincipal(identity) };
        if (idempotencyKey is not null) context.Request.Headers["Idempotency-Key"] = idempotencyKey;
        return new ProspectsController(repository)
        {
            ControllerContext = new ControllerContext { HttpContext = context }
        };
    }

    private static int StatusCode(ActionResult<ProspectResponse> result) =>
        Assert.IsAssignableFrom<ObjectResult>(result.Result).StatusCode
        ?? StatusCodes.Status200OK;

    private static ProspectResponse Prospect(ActionResult<ProspectResponse> result) =>
        Assert.IsType<ProspectResponse>(Assert.IsAssignableFrom<ObjectResult>(result.Result).Value);

    private static void AssertMatch(
        ProspectDuplicateLookupMatch match,
        string normalizedEmail,
        bool exists)
    {
        Assert.Equal(normalizedEmail, match.NormalizedEmail);
        Assert.Equal(exists, match.Exists);
        Assert.Equal("normalized_email", match.MatchedRule);
        Assert.Equal(exists ? ["existing_prospect"] : [], match.MatchTypes);
    }

    private async Task VerifyDisposableMigratedDatabase()
    {
        await using var connection = new SqlConnection(_connectionString);
        await connection.OpenAsync();
        await using var command = new SqlCommand("""
            SELECT DB_NAME(),
                   CASE WHEN COL_LENGTH('lead_management.prospects','normalized_email') IS NOT NULL THEN 1 ELSE 0 END,
                   CASE WHEN EXISTS (
                       SELECT 1 FROM sys.indexes
                       WHERE object_id=OBJECT_ID('lead_management.prospects')
                         AND name='UX_prospects_normalized_email') THEN 1 ELSE 0 END,
                   lead_management.fn_normalize_prospect_email(N'info@bücher.de');
            """, connection);
        await using var reader = await command.ExecuteReaderAsync();
        Assert.True(await reader.ReadAsync());
        var databaseName = reader.GetString(0);
        Assert.Contains("test", databaseName, StringComparison.OrdinalIgnoreCase);
        Assert.Equal(1, reader.GetInt32(1));
        Assert.Equal(1, reader.GetInt32(2));
        Assert.Equal("info@xn--bcher-kva.de", reader.GetString(3));
    }

    private async Task<int> CountByNormalizedEmail(string email)
    {
        await using var connection = new SqlConnection(_connectionString);
        await connection.OpenAsync();
        await using var command = new SqlCommand(
            "SELECT COUNT(*) FROM lead_management.prospects WHERE normalized_email=@email",
            connection);
        command.Parameters.AddWithValue("@email", ProspectEmailNormalizer.Normalize(email)!);
        return Convert.ToInt32(await command.ExecuteScalarAsync());
    }

    private async Task DeleteTestRows(params string[] keys)
    {
        if (keys.Length == 0) return;
        await using var connection = new SqlConnection(_connectionString);
        await connection.OpenAsync();
        await using var command = new SqlCommand(
            "DELETE FROM lead_management.prospects WHERE idempotency_key IN (SELECT value FROM OPENJSON(@keys))",
            connection);
        command.Parameters.AddWithValue("@keys", JsonSerializer.Serialize(keys));
        await command.ExecuteNonQueryAsync();
    }

    private async Task InsertSuppression(string email, bool resubscribed = false)
    {
        await using var connection = new SqlConnection(_connectionString);
        await connection.OpenAsync();
        await using var command = new SqlCommand("""
            INSERT INTO lead_management.unsubscribe_emails(email,source,token_id,resubscribed_at)
            VALUES(@email,'Automated test',NEWID(),CASE WHEN @resubscribed=1 THEN SYSUTCDATETIME() ELSE NULL END)
            """, connection);
        command.Parameters.AddWithValue("@email", ProspectEmailNormalizer.Normalize(email)!);
        command.Parameters.AddWithValue("@resubscribed", resubscribed);
        await command.ExecuteNonQueryAsync();
    }

    private async Task DeleteSuppressions(params string[] emails)
    {
        await using var connection = new SqlConnection(_connectionString);
        await connection.OpenAsync();
        await using var command = new SqlCommand(
            "DELETE FROM lead_management.unsubscribe_emails WHERE email IN (SELECT value FROM OPENJSON(@emails))",
            connection);
        command.Parameters.AddWithValue("@emails", JsonSerializer.Serialize(emails));
        await command.ExecuteNonQueryAsync();
    }
}
