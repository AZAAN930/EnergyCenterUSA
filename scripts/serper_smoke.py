"""Opt-in, single-page Serper contract smoke test with sanitized output."""

import argparse
import asyncio
import json

import httpx

from ecusa_lead_engine.core.config import Settings
from ecusa_lead_engine.models.discovery import DiscoveryRequest
from ecusa_lead_engine.providers.serper import SerperMapsProvider


class InMemoryRequestRecorder:
    """Count smoke-test requests without touching SQL Server."""

    def __init__(self) -> None:
        self.count = 0

    async def record_request(self) -> int:
        self.count += 1
        return self.count


async def run(query: str, zip_code: str, page_number: int) -> None:
    settings = Settings()
    if settings.serper_api_key is None:
        raise RuntimeError("ECUSA_SERPER_API_KEY must be configured for the opt-in smoke test")
    recorder = InMemoryRequestRecorder()
    limits = httpx.Limits(
        max_connections=settings.serper_max_concurrency,
        max_keepalive_connections=settings.serper_max_concurrency,
    )
    async with httpx.AsyncClient(limits=limits) as client:
        provider = SerperMapsProvider(
            client,
            api_key=settings.serper_api_key.get_secret_value(),
            base_url=settings.serper_base_url,
            max_concurrency=settings.serper_max_concurrency,
            timeout_seconds=settings.serper_timeout_seconds,
            retry_attempts=settings.serper_retry_attempts,
            retry_backoff_seconds=settings.serper_retry_backoff_seconds,
        )
        result = await provider.search(
            DiscoveryRequest(query=query, zip_code=zip_code, page=page_number),
            recorder,
        )
    print(
        json.dumps(
            {
                "provider": result.provider,
                "page": result.page,
                "business_count": len(result.businesses),
                "skipped_count": result.skipped_results,
                "location_bias_returned": result.location_bias is not None,
                "http_attempts": recorder.count,
            },
            sort_keys=True,
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", required=True)
    parser.add_argument("--zip-code", required=True)
    parser.add_argument("--page", type=int, default=1)
    arguments = parser.parse_args()
    asyncio.run(run(arguments.query, arguments.zip_code, arguments.page))


if __name__ == "__main__":
    main()
