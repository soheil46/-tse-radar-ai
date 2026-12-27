from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tse_radar.db import models  # noqa: F401
from tse_radar.db.base import Base
from tse_radar.db.models import (
    DataSource,
    Exchange,
    Industry,
    IngestionRun,
    Instrument,
    MarketPrice,
    ProviderInstrumentIdentifier,
    SourcePayload,
    SourceRecord,
)


def create_test_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_schema_creates_with_expected_tables() -> None:
    engine = create_test_engine()

    assert {
        "data_sources",
        "exchanges",
        "industries",
        "instruments",
        "instrument_history",
        "instrument_identifiers",
        "ingestion_runs",
        "source_payloads",
        "source_records",
        "market_prices",
        "codal_filings",
        "dataset_health",
        "data_quality_issues",
    }.issubset(Base.metadata.tables)
    engine.dispose()


def test_identical_payload_retrievals_keep_separate_events() -> None:
    engine = create_test_engine()
    with Session(engine) as session:
        source = DataSource(code="test-source", label="Test source")
        payload = SourcePayload(
            source=source,
            dataset="daily_prices",
            payload_sha256="a" * 64,
            payload={"close": 123},
        )
        first_run = IngestionRun(source=source, dataset="daily_prices")
        second_run = IngestionRun(source=source, dataset="daily_prices")
        session.add_all(
            [
                SourceRecord(
                    payload=payload,
                    ingestion_run=first_run,
                    fetched_at=datetime(2026, 1, 1, 10, tzinfo=UTC),
                    validation_status="accepted",
                ),
                SourceRecord(
                    payload=payload,
                    ingestion_run=second_run,
                    fetched_at=datetime(2026, 1, 1, 11, tzinfo=UTC),
                    validation_status="accepted",
                ),
            ]
        )
        session.commit()

        payloads = session.scalars(select(SourcePayload)).all()
        retrievals = session.scalars(select(SourceRecord).order_by(SourceRecord.fetched_at)).all()

        assert len(payloads) == 1
        assert len(retrievals) == 2
        assert retrievals[0].payload_id == retrievals[1].payload_id == payloads[0].id
        assert retrievals[0].fetched_at < retrievals[1].fetched_at
    engine.dispose()


def test_revised_market_price_preserves_history_and_marks_current_version() -> None:
    engine = create_test_engine()
    with Session(engine) as session:
        source = DataSource(code="test-source", label="Test source")
        exchange = Exchange(code="test-exchange", name="Test exchange")
        industry = Industry(
            classification_system="test",
            code="industry-1",
            name="Test industry",
        )
        instrument = Instrument(
            symbol="TEST",
            exchange=exchange,
            industry=industry,
            valid_from=date(2026, 1, 1),
        )
        first_payload = SourcePayload(
            source=source,
            dataset="daily_prices",
            payload_sha256="b" * 64,
            payload={"close": 100},
        )
        revised_payload = SourcePayload(
            source=source,
            dataset="daily_prices",
            payload_sha256="c" * 64,
            payload={"close": 101},
        )
        first_event = SourceRecord(payload=first_payload, validation_status="accepted")
        revised_event = SourceRecord(payload=revised_payload, validation_status="accepted")
        session.add_all([source, industry, instrument, first_event, revised_event])
        session.flush()

        first_price = MarketPrice(
            instrument=instrument,
            source_id=source.id,
            source_record=first_event,
            trade_date=date(2026, 1, 1),
            revision=1,
            is_current=True,
            close_price=Decimal("100"),
            quality_status="fresh",
        )
        session.add(first_price)
        session.commit()

        first_price.is_current = False
        revised_price = MarketPrice(
            instrument=instrument,
            source_id=source.id,
            source_record=revised_event,
            trade_date=date(2026, 1, 1),
            revision=2,
            is_current=True,
            close_price=Decimal("101"),
            quality_status="fresh",
        )
        session.add(revised_price)
        session.commit()

        versions = session.scalars(select(MarketPrice).order_by(MarketPrice.revision)).all()
        current_versions = session.scalars(
            select(MarketPrice).where(MarketPrice.is_current.is_(True))
        ).all()

        assert len(versions) == 2
        assert [version.revision for version in versions] == [1, 2]
        assert versions[0].close_price == Decimal("100.0000")
        assert versions[1].close_price == Decimal("101.0000")
        assert len(current_versions) == 1
        assert current_versions[0].id == versions[1].id
        assert instrument.industry.code == "industry-1"
        assert instrument.exchange.code == "test-exchange"

        conflicting_payload = SourcePayload(
            source=source,
            dataset="daily_prices",
            payload_sha256="d" * 64,
            payload={"close": 102},
        )
        conflicting_event = SourceRecord(payload=conflicting_payload, validation_status="accepted")
        session.add_all([conflicting_payload, conflicting_event])
        session.flush()
        session.add(
            MarketPrice(
                instrument=instrument,
                source_id=source.id,
                source_record=conflicting_event,
                trade_date=date(2026, 1, 1),
                revision=3,
                is_current=True,
                close_price=Decimal("102"),
                quality_status="fresh",
            )
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
    engine.dispose()


def test_provider_identifiers_do_not_require_global_ticker_uniqueness() -> None:
    engine = create_test_engine()
    with Session(engine) as session:
        source = DataSource(code="test-source", label="Test source")
        first_instrument = Instrument(symbol="DUP", valid_from=date(2026, 1, 1))
        second_instrument = Instrument(symbol="DUP", valid_from=date(2026, 1, 1))
        session.add_all(
            [
                source,
                first_instrument,
                second_instrument,
            ]
        )
        session.flush()
        session.add_all(
            [
                ProviderInstrumentIdentifier(
                    source=source,
                    instrument=first_instrument,
                    identifier_type="ticker",
                    external_id="DUP",
                    valid_from=date(2026, 1, 1),
                ),
                ProviderInstrumentIdentifier(
                    source=source,
                    instrument=second_instrument,
                    identifier_type="ticker",
                    external_id="DUP",
                    valid_from=date(2026, 1, 1),
                ),
            ]
        )
        session.commit()

        identifiers = session.scalars(select(ProviderInstrumentIdentifier)).all()
        assert len(identifiers) == 2
        assert identifiers[0].instrument_id != identifiers[1].instrument_id
    engine.dispose()
