"""Foundation API routes."""

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from ecusa_lead_engine.core.metrics import HTTP_HEALTH_REQUESTS
from ecusa_lead_engine.models.health import HealthResponse

router = APIRouter()
metrics_router = APIRouter()


@router.get("/health", response_model=HealthResponse, tags=["health"])
async def health() -> HealthResponse:
    """Report process liveness without checking external dependencies."""
    HTTP_HEALTH_REQUESTS.inc()
    return HealthResponse(status="ok")


@metrics_router.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    """Expose the default Prometheus registry in the text exposition format."""
    return Response(content=generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})
