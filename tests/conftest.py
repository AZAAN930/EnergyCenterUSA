"""Shared pytest fixtures."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from ecusa_lead_engine.api.app import create_app
from ecusa_lead_engine.core.config import Settings


@pytest.fixture
def app() -> FastAPI:
    return create_app(Settings(environment="test", metrics_enabled=True, _env_file=None))


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
