using Backend.Contracts;
using Backend.Data;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace Backend.Controllers;

[ApiController]
[Authorize(Policy="suppression.read")]
[Route("api/dnd-emails")]
public sealed class DndEmailsController(DndEmailsRepository repository):ControllerBase
{
    [HttpGet]
    public async Task<ActionResult<IReadOnlyList<DndEmailResponse>>> GetAll(CancellationToken token)=>Ok(await repository.GetAllAsync(token));
}
