import asyncio
from collections.abc import Callable, Iterator
from typing import Any

import httpx
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from tse_radar.db.session import get_session
from tse_radar.main import app


async def request(path: str) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        return await client.get(path)


def override_session(factory: Callable[[], Any]) -> None:
    def dependency() -> Iterator[Any]:
        yield factory()

    app.dependency_overrides[get_session] = dependency


def test_liveness_reports_alive() -> None:
    response = asyncio.run(request("/health/live"))

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_readiness_checks_database() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    override_session(sessionmaker(bind=engine))

    try:
        response = asyncio.run(request("/health/ready"))
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "available"}


def test_readiness_reports_database_failure() -> None:
    class BrokenSession:
        def execute(self, statement: Any) -> None:
            raise SQLAlchemyError("database unavailable")

    override_session(BrokenSession)
    try:
        response = asyncio.run(request("/health/ready"))
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"] == {"status": "not_ready", "dependency": "database"}
