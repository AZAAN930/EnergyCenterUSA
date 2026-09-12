"""Persistent schedule management routes intended for the .NET backend."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError

from ecusa_lead_engine.api.dependencies import get_schedule_service
from ecusa_lead_engine.models.jobs import JobResponse
from ecusa_lead_engine.models.schedules import (
    ScheduleCreate,
    ScheduleResponse,
    ScheduleUpdate,
)
from ecusa_lead_engine.repositories.errors import RecordNotFoundError
from ecusa_lead_engine.services.schedules import ScheduleService

router = APIRouter(prefix="/api/v1/schedules", tags=["schedules"])


@router.post("", response_model=ScheduleResponse, status_code=status.HTTP_201_CREATED)
async def create_schedule(
    values: ScheduleCreate,
    service: Annotated[ScheduleService, Depends(get_schedule_service)],
) -> ScheduleResponse:
    return await service.create(values)


@router.get("", response_model=list[ScheduleResponse])
async def list_schedules(
    service: Annotated[ScheduleService, Depends(get_schedule_service)],
) -> list[ScheduleResponse]:
    return await service.list()


@router.get("/{schedule_id}", response_model=ScheduleResponse)
async def get_schedule(
    schedule_id: UUID,
    service: Annotated[ScheduleService, Depends(get_schedule_service)],
) -> ScheduleResponse:
    try:
        return await service.get(schedule_id)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.patch("/{schedule_id}", response_model=ScheduleResponse)
async def update_schedule(
    schedule_id: UUID,
    values: ScheduleUpdate,
    service: Annotated[ScheduleService, Depends(get_schedule_service)],
) -> ScheduleResponse:
    try:
        return await service.update(schedule_id, values)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(include_input=False),
        ) from exc


@router.post(
    "/{schedule_id}/run-now",
    response_model=JobResponse,
    status_code=status.HTTP_201_CREATED,
)
async def run_schedule_now(
    schedule_id: UUID,
    service: Annotated[ScheduleService, Depends(get_schedule_service)],
) -> JobResponse:
    try:
        return await service.run_now(schedule_id)
    except RecordNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
