"""Short-transaction persistence for actual provider request usage."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ecusa_lead_engine.repositories.jobs import JobRepository


class SerperRequestRecorder:
    """Commit each provider request count independently from discovery-page work."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        job_id: UUID,
    ) -> None:
        self._session_factory = session_factory
        self._job_id = job_id

    async def record_request(self) -> int:
        async with self._session_factory.begin() as session:
            return await JobRepository(session).increment_serper_request_count(self._job_id)


class GooglePlacesRequestRecorder:
    """Commit each Google Places charge independently from page persistence."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        job_id: UUID,
    ) -> None:
        self._session_factory = session_factory
        self._job_id = job_id

    async def record_request(self) -> int:
        async with self._session_factory.begin() as session:
            return await JobRepository(session).increment_google_places_request_count(self._job_id)


class AddressValidationRequestRecorder:
    """Commit each Google Address Validation charge before network dispatch."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        job_id: UUID,
    ) -> None:
        self._session_factory = session_factory
        self._job_id = job_id

    async def record_request(self) -> int:
        async with self._session_factory.begin() as session:
            return await JobRepository(session).increment_address_validation_request_count(
                self._job_id
            )
