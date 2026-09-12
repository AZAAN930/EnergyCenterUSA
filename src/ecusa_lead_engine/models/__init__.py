"""Validated API and domain contracts."""

from ecusa_lead_engine.models.persistence import CandidateStatus, JobStatus
from ecusa_lead_engine.models.requests import RequestSource, ScrapeRequest

__all__ = ["CandidateStatus", "JobStatus", "RequestSource", "ScrapeRequest"]
