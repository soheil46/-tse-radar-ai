from sqlalchemy import create_engine

from tse_radar.db import models  # noqa: F401
from tse_radar.db.base import Base


def test_schema_creates_with_expected_tables() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)

    assert {
        "data_sources",
        "instruments",
        "instrument_history",
        "ingestion_runs",
        "source_records",
        "market_prices",
        "codal_filings",
        "dataset_health",
        "data_quality_issues",
    }.issubset(Base.metadata.tables)
