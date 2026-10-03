using System.Reflection;
using Backend.Contracts;
using Backend.Controllers;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;

namespace Backend.Tests;

public sealed class InternalProspectDuplicatesControllerTests
{
    [Fact]
    public void Endpoint_has_the_required_route_and_authentication_policy()
    {
        var controllerType = typeof(InternalProspectDuplicatesController);
        var route = controllerType.GetCustomAttribute<RouteAttribute>();
        var authorize = controllerType.GetCustomAttribute<AuthorizeAttribute>();

        Assert.Equal("api/internal/prospects/duplicates:lookup", route?.Template);
        Assert.Equal("module:prospects", authorize?.Policy);
    }

    [Fact]
    public async Task Endpoint_rejects_batches_over_the_bound_before_querying_SQL_Server()
    {
        var repository = new ProspectsRepository(
            new SqlConnectionFactory("Server=unused"),
            NullLogger<ProspectsRepository>.Instance,
            new TestTenantContext(Guid.NewGuid()));
        var controller = new InternalProspectDuplicatesController(repository);
        var request = new ProspectDuplicateLookupRequest(
            Enumerable.Repeat("sales@example.com", InternalProspectDuplicatesController.MaximumBatchSize + 1).ToArray());

        var result = await controller.Lookup(request, CancellationToken.None);

        Assert.IsType<BadRequestObjectResult>(result.Result);
    }
}
