"""Phase 3 entry routes that normalize and persist jobs without executing them."""

import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import ValidationError

from ecusa_lead_engine.adapters.bulk import BulkUploadError, extract_zip_codes
from ecusa_lead_engine.adapters.intents import IntentParser, IntentParserError
from ecusa_lead_engine.api.dependencies import (
    get_intent_parser,
    get_job_cancellation_service,
    get_job_creation_service,
    get_job_read_service,
)
from ecusa_lead_engine.models.jobs import (
    DailyProspectQuotaResponse,
    JobRecoveryResponse,
    JobResponse,
    MissingFieldsResponse,
    NaturalLanguageJobRequest,
)
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest
from ecusa_lead_engine.repositories.errors import (
    JobCancellationConflictError,
    RecordNotFoundError,
)
from ecusa_lead_engine.services.jobs import (
    JobCancellationService,
    JobCreationService,
    JobReadService,
)

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("/quota/daily", response_model=DailyProspectQuotaResponse)
async def get_daily_prospect_quota(
    company_id: UUID,
    owner_user_id: UUID,
    service: Annotated[JobReadService, Depends(get_job_read_service)],
    daily_prospect_limit: Annotated[int | None, Query(ge=1, le=100_000)] = None,
) -> DailyProspectQuotaResponse:
    return await service.get_daily_quota(owner_user_id, daily_prospect_limit, company_id)


@router.post("/{job_id}/cancel", response_model=JobRecoveryResponse)
async def cancel_job(
    job_id: UUID,
    company_id: UUID,
    service: Annotated[JobCancellationService, Depends(get_job_cancellation_service)],
) -> JobRecoveryResponse:
    try:
        return await service.cancel(job_id, company_id)
    except RecordNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="job was not found",
        ) from exc
    except JobCancellationConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="terminal job cannot be cancelled",
        ) from exc


@router.get("/{job_id}", response_model=JobRecoveryResponse)
async def get_job(
    job_id: UUID,
    company_id: UUID,
    service: Annotated[JobReadService, Depends(get_job_read_service)],
) -> JobRecoveryResponse:
    try:
        return await service.get_job(job_id, company_id)
    except RecordNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="job was not found",
        ) from exc


@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
async def create_structured_job(
    request: ScrapeRequest,
    service: Annotated[JobCreationService, Depends(get_job_creation_service)],
) -> JobResponse:
    """Persist one validated structured request without starting scraper work."""
    if request.company_id is None or request.user_id is None:
        raise HTTPException(status_code=422, detail="company_id and user_id are required")
    return await service.create(request, RequestSource.STRUCTURED_API)


@router.post("/from-file", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
async def create_bulk_job(
    file: Annotated[UploadFile, File()],
    target_leads: Annotated[int, Form(gt=0)],
    company_id: Annotated[UUID, Form()],
    user_id: Annotated[UUID, Form()],
    http_request: Request,
    service: Annotated[JobCreationService, Depends(get_job_creation_service)],
    business_types: Annotated[list[str] | None, Form()] = None,
    exclusions: Annotated[list[str] | None, Form()] = None,
) -> JobResponse:
    """Extract ZIPs from a bounded CSV/XLSX upload and persist the canonical request."""
    maximum = http_request.app.state.settings.bulk_upload_max_bytes
    data = await file.read(maximum + 1)
    if len(data) > maximum:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="uploaded file exceeds the size limit",
        )
    try:
        zip_codes = await asyncio.to_thread(
            extract_zip_codes, data, file.filename, file.content_type
        )
        request = ScrapeRequest(
            company_id=company_id,
            user_id=user_id,
            target_leads=target_leads,
            zip_codes=zip_codes,
            business_types=business_types or [],
            exclusions=exclusions or [],
        )
    except (BulkUploadError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return await service.create(request, RequestSource.BULK_UPLOAD)


@router.post(
    "/from-text",
    response_model=JobResponse | MissingFieldsResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_natural_language_job(
    request: NaturalLanguageJobRequest,
    response: Response,
    service: Annotated[JobCreationService, Depends(get_job_creation_service)],
    parser: Annotated[IntentParser, Depends(get_intent_parser)],
) -> JobResponse | MissingFieldsResponse:
    """Parse intent, require canonical validation, and persist only complete requests."""
    if request.company_id is None or request.user_id is None:
        raise HTTPException(status_code=422, detail="company_id and user_id are required")
    try:
        parsed = await parser.parse(request.text)
    except IntentParserError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="intent parser returned invalid output",
        ) from exc
    if parsed.missing_fields:
        response.status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
        return MissingFieldsResponse(missing_fields=parsed.missing_fields)
    try:
        normalized = parsed.to_scrape_request().model_copy(
            update={"company_id": request.company_id, "user_id": request.user_id}
        )
    except (IntentParserError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="intent parser returned invalid output",
        ) from exc
    return await service.create(normalized, RequestSource.NATURAL_LANGUAGE)
