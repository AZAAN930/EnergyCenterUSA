"""SQLAlchemy models for the Python-owned scraper tables."""

from datetime import datetime, time
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, text
from sqlalchemy.dialects.mssql import (
    BIT,
    DATETIME2,
    FLOAT,
    INTEGER,
    NVARCHAR,
    TIME,
    UNIQUEIDENTIFIER,
)
from sqlalchemy.orm import Mapped, mapped_column

from ecusa_lead_engine.db.base import SCRAPER_SCHEMA, Base
from ecusa_lead_engine.db.types import PydanticJSONText
from ecusa_lead_engine.models.conversations import (
    ConversationMessage,
    ConversationMissingField,
    ConversationStatus,
    PendingConversationRequest,
    ProcessedConversationMessage,
)
from ecusa_lead_engine.models.persistence import (
    CandidateStatus,
    DeliveryStatus,
    EmailCandidateRecord,
    EmailClassification,
    EmailVerificationRecord,
    JobStatus,
    ReservationStatus,
    ZipState,
)
from ecusa_lead_engine.models.requests import RequestListItem, RequestSource, ZipCode
from ecusa_lead_engine.models.schedules import RecurrenceType, Weekday

UTC_NOW = text("SYSUTCDATETIME()")
SYSTEM_USER_ID = UUID(int=0)
SYSTEM_USER_ID_SQL = "00000000-0000-0000-0000-000000000000"


def enum_values(enum_type: type) -> str:
    """Render a safe SQL literal list for an internal string enum."""
    return ", ".join(f"'{member.value}'" for member in enum_type)


class Job(Base):
    """Durable global scrape request and authoritative counters."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("requested_total > 0", name="requested_total_positive"),
        CheckConstraint("verified_count >= 0", name="verified_count_nonnegative"),
        CheckConstraint("reserved_count >= 0", name="reserved_count_nonnegative"),
        CheckConstraint("delivered_count >= 0", name="delivered_count_nonnegative"),
        CheckConstraint("serper_request_count >= 0", name="serper_count_nonnegative"),
        CheckConstraint("google_places_request_count >= 0", name="google_places_count_nonnegative"),
        CheckConstraint(
            "address_validation_request_count >= 0",
            name="address_validation_count_nonnegative",
        ),
        CheckConstraint("reserved_count <= requested_total", name="reserved_within_target"),
        CheckConstraint("reserved_count <= verified_count", name="reserved_within_verified"),
        CheckConstraint("delivered_count <= reserved_count", name="delivered_within_reserved"),
        CheckConstraint("ISJSON(business_types) = 1", name="business_types_json"),
        CheckConstraint("ISJSON(exclusions) = 1", name="exclusions_json"),
        CheckConstraint("ISJSON(requested_zip_codes) = 1", name="requested_zips_json"),
        CheckConstraint("ISJSON(zip_state) = 1", name="zip_state_json"),
        CheckConstraint(
            f"request_source IN ({enum_values(RequestSource)})", name="request_source_values"
        ),
        CheckConstraint(f"status IN ({enum_values(JobStatus)})", name="job_status_values"),
        Index("ix_jobs_status_updated_at", "status", "updated_at"),
        Index(
            "ix_jobs_company_owner_status", "company_id", "owner_user_id", "status", "created_at"
        ),
        {"schema": SCRAPER_SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        UNIQUEIDENTIFIER,
        primary_key=True,
        default=uuid4,
        server_default=text("NEWSEQUENTIALID()"),
    )
    company_id: Mapped[UUID] = mapped_column(UNIQUEIDENTIFIER, nullable=False)
    correlation_id: Mapped[str] = mapped_column(NVARCHAR(100), unique=True, nullable=False)
    owner_user_id: Mapped[UUID] = mapped_column(
        UNIQUEIDENTIFIER,
        nullable=False,
        default=lambda: SYSTEM_USER_ID,
        server_default=SYSTEM_USER_ID_SQL,
    )
    request_source: Mapped[str] = mapped_column(NVARCHAR(32), nullable=False)
    requested_total: Mapped[int] = mapped_column(INTEGER, nullable=False)
    business_types: Mapped[list[RequestListItem]] = mapped_column(
        PydanticJSONText(list[RequestListItem]), nullable=False, default=list, server_default="[]"
    )
    exclusions: Mapped[list[RequestListItem]] = mapped_column(
        PydanticJSONText(list[RequestListItem]), nullable=False, default=list, server_default="[]"
    )
    requested_zip_codes: Mapped[list[ZipCode]] = mapped_column(
        PydanticJSONText(list[ZipCode]), nullable=False
    )
    zip_state: Mapped[ZipState] = mapped_column(PydanticJSONText(ZipState), nullable=False)
    status: Mapped[str] = mapped_column(
        NVARCHAR(32),
        nullable=False,
        default=JobStatus.PENDING,
        server_default=JobStatus.PENDING.value,
    )
    verified_count: Mapped[int] = mapped_column(
        INTEGER, nullable=False, default=0, server_default="0"
    )
    reserved_count: Mapped[int] = mapped_column(
        INTEGER, nullable=False, default=0, server_default="0"
    )
    delivered_count: Mapped[int] = mapped_column(
        INTEGER, nullable=False, default=0, server_default="0"
    )
    serper_request_count: Mapped[int] = mapped_column(
        INTEGER, nullable=False, default=0, server_default="0"
    )
    google_places_request_count: Mapped[int] = mapped_column(
        INTEGER, nullable=False, default=0, server_default="0"
    )
    address_validation_request_count: Mapped[int] = mapped_column(
        INTEGER, nullable=False, default=0, server_default="0"
    )
    failure_summary: Mapped[str | None] = mapped_column(NVARCHAR(None))
    created_at: Mapped[datetime] = mapped_column(DATETIME2, nullable=False, server_default=UTC_NOW)
    started_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME2, nullable=False, server_default=UTC_NOW, server_onupdate=UTC_NOW
    )
    completed_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    lease_owner: Mapped[UUID | None] = mapped_column(UNIQUEIDENTIFIER)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    lease_owner: Mapped[UUID | None] = mapped_column(UNIQUEIDENTIFIER)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DATETIME2)


class Conversation(Base):
    """Bounded durable intake state before and after one job is created."""

    __tablename__ = "conversations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id"],
            [f"{SCRAPER_SCHEMA}.jobs.id"],
            name="fk_conversations_job_id_jobs",
            ondelete="NO ACTION",
        ),
        CheckConstraint(
            f"status IN ({enum_values(ConversationStatus)})",
            name="conversation_status_values",
        ),
        CheckConstraint("ISJSON(pending_request) = 1", name="pending_request_json"),
        CheckConstraint("ISJSON(missing_fields) = 1", name="missing_fields_json"),
        CheckConstraint("ISJSON(messages) = 1", name="messages_json"),
        CheckConstraint("ISJSON(processed_messages) = 1", name="processed_messages_json"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "status <> 'job_created' OR job_id IS NOT NULL",
            name="created_requires_job",
        ),
        Index("ix_conversations_status_expires", "status", "expires_at"),
        Index("ix_conversations_company_owner", "company_id", "owner_user_id", "updated_at"),
        {"schema": SCRAPER_SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        UNIQUEIDENTIFIER,
        primary_key=True,
        default=uuid4,
        server_default=text("NEWSEQUENTIALID()"),
    )
    company_id: Mapped[UUID] = mapped_column(UNIQUEIDENTIFIER, nullable=False)
    owner_user_id: Mapped[UUID] = mapped_column(
        UNIQUEIDENTIFIER,
        nullable=False,
        default=lambda: SYSTEM_USER_ID,
        server_default=SYSTEM_USER_ID_SQL,
    )
    status: Mapped[str] = mapped_column(
        NVARCHAR(32),
        nullable=False,
        default=ConversationStatus.COLLECTING,
        server_default=ConversationStatus.COLLECTING.value,
    )
    pending_request: Mapped[PendingConversationRequest] = mapped_column(
        PydanticJSONText(PendingConversationRequest),
        nullable=False,
        default=PendingConversationRequest,
        server_default="{}",
    )
    missing_fields: Mapped[list[ConversationMissingField]] = mapped_column(
        PydanticJSONText(list[ConversationMissingField]),
        nullable=False,
        default=list,
        server_default="[]",
    )
    messages: Mapped[list[ConversationMessage]] = mapped_column(
        PydanticJSONText(list[ConversationMessage]),
        nullable=False,
        default=list,
        server_default="[]",
    )
    processed_messages: Mapped[list[ProcessedConversationMessage]] = mapped_column(
        PydanticJSONText(list[ProcessedConversationMessage]),
        nullable=False,
        default=list,
        server_default="[]",
    )
    job_id: Mapped[UUID | None] = mapped_column(UNIQUEIDENTIFIER)
    last_client_message_id: Mapped[str | None] = mapped_column(NVARCHAR(100))
    version: Mapped[int] = mapped_column(INTEGER, nullable=False, default=1, server_default="1")
    expires_at: Mapped[datetime] = mapped_column(DATETIME2, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME2, nullable=False, server_default=UTC_NOW)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME2, nullable=False, server_default=UTC_NOW, server_onupdate=UTC_NOW
    )


class Candidate(Base):
    """Durable discovered business, verification, reservation, and delivery state."""

    __tablename__ = "candidates"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id"],
            [f"{SCRAPER_SCHEMA}.jobs.id"],
            name="fk_candidates_job_id_jobs",
            ondelete="NO ACTION",
        ),
        CheckConstraint("ISJSON(discovered_email_candidates) = 1", name="email_candidates_json"),
        CheckConstraint("ISJSON(email_verification_evidence) = 1", name="email_evidence_json"),
        CheckConstraint("delivery_attempts >= 0", name="delivery_attempts_nonnegative"),
        CheckConstraint("work_attempts >= 0", name="work_attempts_nonnegative"),
        CheckConstraint(
            "(work_owner IS NULL AND work_lease_expires_at IS NULL) OR "
            "(work_owner IS NOT NULL AND work_lease_expires_at IS NOT NULL)",
            name="work_lease_pair",
        ),
        CheckConstraint(
            f"processing_state IN ({enum_values(CandidateStatus)})",
            name="candidate_state_values",
        ),
        CheckConstraint(
            f"email_classification IN ({enum_values(EmailClassification)})",
            name="email_class_values",
        ),
        CheckConstraint(
            f"reservation_state IN ({enum_values(ReservationStatus)})",
            name="reservation_state_values",
        ),
        CheckConstraint(
            f"delivery_state IN ({enum_values(DeliveryStatus)})",
            name="delivery_state_values",
        ),
        CheckConstraint(
            "reservation_state <> 'reserved' OR "
            "(normalized_email IS NOT NULL AND email_classification = 'verified')",
            name="reserved_email_verified",
        ),
        CheckConstraint(
            "reservation_state <> 'reserved' OR delivery_idempotency_key IS NOT NULL",
            name="reserved_idempotency_key",
        ),
        CheckConstraint(
            "processing_state NOT IN ('verified', 'reserved', 'pending_delivery', "
            "'delivering', 'delivered', 'retry') OR "
            "(final_verified_email IS NOT NULL AND normalized_email IS NOT NULL "
            "AND email_classification = 'verified')",
            name="accepted_email_verified",
        ),
        CheckConstraint("zip_code LIKE '[0-9][0-9][0-9][0-9][0-9]'", name="zip_code_five_digits"),
        Index("ix_candidates_company_owner_job", "company_id", "owner_user_id", "job_id"),
        Index("ix_candidates_company_job_processing", "company_id", "job_id", "processing_state"),
        Index(
            "uq_candidates_job_provider_place",
            "job_id",
            "discovery_provider",
            "provider_place_id",
            unique=True,
            mssql_where=text("provider_place_id IS NOT NULL"),
        ),
        Index(
            "uq_candidates_company_reserved_email",
            "company_id",
            "normalized_email",
            unique=True,
            mssql_where=text("normalized_email IS NOT NULL AND reservation_state = 'reserved'"),
        ),
        Index(
            "uq_candidates_company_reserved_phone",
            "company_id",
            "normalized_phone",
            unique=True,
            mssql_where=text("normalized_phone IS NOT NULL AND reservation_state = 'reserved'"),
        ),
        Index(
            "uq_candidates_company_reserved_business_identity",
            "company_id",
            "normalized_business_name",
            "normalized_address",
            unique=True,
            mssql_where=text("reservation_state = 'reserved'"),
        ),
        Index(
            "uq_candidates_company_delivery_idempotency_key",
            "company_id",
            "delivery_idempotency_key",
            unique=True,
            mssql_where=text("delivery_idempotency_key IS NOT NULL"),
        ),
        Index("ix_candidates_delivery_ready", "delivery_state", "next_delivery_attempt_at"),
        Index(
            "ix_candidates_work_ready",
            "processing_state",
            "next_work_attempt_at",
            "work_lease_expires_at",
            "work_claimed_at",
            "job_id",
            "zip_code",
            "created_at",
        ),
        {"schema": SCRAPER_SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        UNIQUEIDENTIFIER,
        primary_key=True,
        default=uuid4,
        server_default=text("NEWSEQUENTIALID()"),
    )
    company_id: Mapped[UUID] = mapped_column(UNIQUEIDENTIFIER, nullable=False)
    owner_user_id: Mapped[UUID] = mapped_column(UNIQUEIDENTIFIER, nullable=False)
    job_id: Mapped[UUID] = mapped_column(UNIQUEIDENTIFIER, nullable=False)
    discovery_provider: Mapped[str] = mapped_column(NVARCHAR(50), nullable=False)
    provider_place_id: Mapped[str | None] = mapped_column(NVARCHAR(255))
    business_name: Mapped[str] = mapped_column(NVARCHAR(300), nullable=False)
    normalized_business_name: Mapped[str] = mapped_column(NVARCHAR(300), nullable=False)
    address: Mapped[str] = mapped_column(NVARCHAR(500), nullable=False)
    normalized_address: Mapped[str] = mapped_column(NVARCHAR(500), nullable=False)
    zip_code: Mapped[str] = mapped_column(NVARCHAR(5), nullable=False)
    phone: Mapped[str | None] = mapped_column(NVARCHAR(64))
    normalized_phone: Mapped[str | None] = mapped_column(NVARCHAR(32))
    website: Mapped[str | None] = mapped_column(NVARCHAR(2048))
    domain: Mapped[str | None] = mapped_column(NVARCHAR(255))
    category: Mapped[str | None] = mapped_column(NVARCHAR(255))
    latitude: Mapped[float | None] = mapped_column(FLOAT)
    longitude: Mapped[float | None] = mapped_column(FLOAT)
    processing_state: Mapped[str] = mapped_column(
        NVARCHAR(32),
        nullable=False,
        default=CandidateStatus.DISCOVERED,
        server_default=CandidateStatus.DISCOVERED.value,
    )
    rejection_reason: Mapped[str | None] = mapped_column(NVARCHAR(100))
    discovered_email_candidates: Mapped[list[EmailCandidateRecord]] = mapped_column(
        PydanticJSONText(list[EmailCandidateRecord]),
        nullable=False,
        default=list,
        server_default="[]",
    )
    email_verification_evidence: Mapped[list[EmailVerificationRecord]] = mapped_column(
        PydanticJSONText(list[EmailVerificationRecord]),
        nullable=False,
        default=list,
        server_default="[]",
    )
    final_verified_email: Mapped[str | None] = mapped_column(NVARCHAR(320))
    normalized_email: Mapped[str | None] = mapped_column(NVARCHAR(320))
    email_classification: Mapped[str] = mapped_column(
        NVARCHAR(32),
        nullable=False,
        default=EmailClassification.UNCHECKED,
        server_default=EmailClassification.UNCHECKED.value,
    )
    reservation_state: Mapped[str] = mapped_column(
        NVARCHAR(32),
        nullable=False,
        default=ReservationStatus.NONE,
        server_default=ReservationStatus.NONE.value,
    )
    delivery_state: Mapped[str] = mapped_column(
        NVARCHAR(32),
        nullable=False,
        default=DeliveryStatus.NOT_READY,
        server_default=DeliveryStatus.NOT_READY.value,
    )
    delivery_attempts: Mapped[int] = mapped_column(
        INTEGER, nullable=False, default=0, server_default="0"
    )
    next_delivery_attempt_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    last_delivery_error: Mapped[str | None] = mapped_column(NVARCHAR(None))
    delivery_idempotency_key: Mapped[UUID | None] = mapped_column(UNIQUEIDENTIFIER)
    work_owner: Mapped[str | None] = mapped_column(NVARCHAR(100))
    work_lease_expires_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    work_claimed_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    work_attempts: Mapped[int] = mapped_column(
        INTEGER, nullable=False, default=0, server_default="0"
    )
    next_work_attempt_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    work_failure_code: Mapped[str | None] = mapped_column(NVARCHAR(100))
    created_at: Mapped[datetime] = mapped_column(DATETIME2, nullable=False, server_default=UTC_NOW)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME2, nullable=False, server_default=UTC_NOW, server_onupdate=UTC_NOW
    )


class Schedule(Base):
    """Durable schedule definition and automatic occurrence state."""

    __tablename__ = "schedules"
    __table_args__ = (
        CheckConstraint("target_leads > 0", name="target_leads_positive"),
        CheckConstraint("ISJSON(zip_codes) = 1", name="zip_codes_json"),
        CheckConstraint("ISJSON(business_types) = 1", name="business_types_json"),
        CheckConstraint("ISJSON(exclusions) = 1", name="exclusions_json"),
        CheckConstraint("ISJSON(weekdays) = 1", name="weekdays_json"),
        CheckConstraint(
            f"recurrence_type IN ({enum_values(RecurrenceType)})",
            name="recurrence_type_values",
        ),
        CheckConstraint(
            "(recurrence_type = 'one_time' AND one_time_at IS NOT NULL "
            "AND time_of_day IS NULL AND JSON_VALUE(weekdays, '$[0]') IS NULL) OR "
            "(recurrence_type = 'daily' AND one_time_at IS NULL "
            "AND time_of_day IS NOT NULL AND JSON_VALUE(weekdays, '$[0]') IS NULL) OR "
            "(recurrence_type = 'weekly' AND one_time_at IS NULL "
            "AND time_of_day IS NOT NULL AND JSON_VALUE(weekdays, '$[0]') IS NOT NULL)",
            name="recurrence_fields",
        ),
        ForeignKeyConstraint(
            ["last_created_job_id"],
            [f"{SCRAPER_SCHEMA}.jobs.id"],
            name="fk_schedules_last_created_job_id_jobs",
            ondelete="NO ACTION",
        ),
        Index("ix_schedules_due", "enabled", "next_run_at"),
        Index("ix_schedules_company_owner", "company_id", "owner_user_id", "created_at"),
        {"schema": SCRAPER_SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        UNIQUEIDENTIFIER,
        primary_key=True,
        default=uuid4,
        server_default=text("NEWSEQUENTIALID()"),
    )
    company_id: Mapped[UUID] = mapped_column(UNIQUEIDENTIFIER, nullable=False)
    owner_user_id: Mapped[UUID] = mapped_column(
        UNIQUEIDENTIFIER,
        nullable=False,
        default=lambda: SYSTEM_USER_ID,
        server_default=SYSTEM_USER_ID_SQL,
    )
    name: Mapped[str | None] = mapped_column(NVARCHAR(200))
    enabled: Mapped[bool] = mapped_column(BIT, nullable=False, default=True, server_default="1")
    recurrence_type: Mapped[str] = mapped_column(NVARCHAR(16), nullable=False)
    timezone: Mapped[str] = mapped_column(NVARCHAR(100), nullable=False)
    one_time_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    time_of_day: Mapped[time | None] = mapped_column(TIME)
    weekdays: Mapped[list[Weekday]] = mapped_column(
        PydanticJSONText(list[Weekday]), nullable=False, default=list, server_default="[]"
    )
    target_leads: Mapped[int] = mapped_column(INTEGER, nullable=False)
    zip_codes: Mapped[list[ZipCode]] = mapped_column(
        PydanticJSONText(list[ZipCode]), nullable=False
    )
    business_types: Mapped[list[RequestListItem]] = mapped_column(
        PydanticJSONText(list[RequestListItem]), nullable=False, default=list, server_default="[]"
    )
    exclusions: Mapped[list[RequestListItem]] = mapped_column(
        PydanticJSONText(list[RequestListItem]), nullable=False, default=list, server_default="[]"
    )
    next_run_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    last_run_at: Mapped[datetime | None] = mapped_column(DATETIME2)
    last_created_job_id: Mapped[UUID | None] = mapped_column(UNIQUEIDENTIFIER)
    created_at: Mapped[datetime] = mapped_column(DATETIME2, nullable=False, server_default=UTC_NOW)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME2, nullable=False, server_default=UTC_NOW, server_onupdate=UTC_NOW
    )
