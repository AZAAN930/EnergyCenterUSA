"""Application resource cleanup regression tests."""

import asyncio
from types import SimpleNamespace

import pytest

from ecusa_lead_engine.api.app import _shutdown_application


class Closable:
    def __init__(self) -> None:
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1


@pytest.mark.asyncio
async def test_shutdown_disposes_http_clients_and_scrapling_adapter() -> None:
    clients = [Closable(), Closable(), Closable(), Closable()]

    class Engine:
        def __init__(self) -> None:
            self.disposed = 0

        async def dispose(self, *, close: bool = True) -> None:
            assert close is True
            self.disposed += 1

    engine = Engine()
    state = SimpleNamespace(
        job_task=None,
        job_stop_event=asyncio.Event(),
        candidate_task=None,
        candidate_stop_event=asyncio.Event(),
        candidate_worker=None,
        delivery_task=None,
        delivery_stop_event=asyncio.Event(),
        delivery_http_client=clients[0],
        serper_http_client=clients[1],
        smarty_http_client=clients[2],
        crawler_fetch_adapter=clients[3],
        engine=engine,
    )
    application = SimpleNamespace(state=state)

    await _shutdown_application(application)  # type: ignore[arg-type]
    await _shutdown_application(application)  # type: ignore[arg-type]

    assert [client.closed for client in clients] == [2, 2, 2, 2]
    assert engine.disposed == 2
