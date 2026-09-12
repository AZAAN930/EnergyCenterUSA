"""Focused persistence repositories for scraper-owned state."""

from ecusa_lead_engine.repositories.candidates import (
    CandidateRepository,
    DuplicateKind,
    ReservationResult,
)
from ecusa_lead_engine.repositories.conversations import ConversationRepository
from ecusa_lead_engine.repositories.jobs import JobRepository
from ecusa_lead_engine.repositories.schedules import ScheduleRepository
from ecusa_lead_engine.repositories.telemetry import SerperRequestRecorder

__all__ = [
    "CandidateRepository",
    "ConversationRepository",
    "DuplicateKind",
    "JobRepository",
    "ReservationResult",
    "ScheduleRepository",
    "SerperRequestRecorder",
]
