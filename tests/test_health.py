"""Tests for application health and metrics endpoints."""

from httpx import AsyncClient


async def test_health_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_metrics_are_exposed(client: AsyncClient) -> None:
    await client.get("/health")
    response = await client.get("/metrics")

    assert response.status_code == 200
    assert "ecusa_lead_engine_health_requests_total" in response.text
