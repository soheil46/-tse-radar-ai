import os
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from tse_radar.db.models import DataSource, Instrument, ProviderInstrumentIdentifier

TEST_DATABASE_URL = os.getenv("TSE_RADAR_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    TEST_DATABASE_URL is None,
    reason="set TSE_RADAR_TEST_DATABASE_URL to run PostgreSQL-only constraint tests",
)


def test_provider_identifier_cannot_have_overlapping_instrument_mappings() -> None:
    assert TEST_DATABASE_URL is not None
    engine = create_engine(TEST_DATABASE_URL)
    transaction = None

    try:
        with Session(engine) as session:
            transaction = session.begin()
            source = DataSource(code=f"pg-{uuid4().hex[:24]}", label="Constraint test")
            first_instrument = Instrument(symbol="DUP", valid_from=date(2026, 1, 1))
            second_instrument = Instrument(symbol="DUP", valid_from=date(2026, 1, 1))
            session.add_all([source, first_instrument, second_instrument])
            session.flush()

            first_mapping = ProviderInstrumentIdentifier(
                source_id=source.id,
                instrument_id=first_instrument.id,
                identifier_type="ticker",
                external_id="DUP",
                scope="market-a",
                valid_from=date(2026, 1, 1),
                valid_to=date(2026, 1, 10),
            )
            adjacent_mapping = ProviderInstrumentIdentifier(
                source_id=source.id,
                instrument_id=second_instrument.id,
                identifier_type="ticker",
                external_id="DUP",
                scope="market-a",
                valid_from=date(2026, 1, 11),
                valid_to=date(2026, 1, 20),
            )
            conflicting_mapping = ProviderInstrumentIdentifier(
                source_id=source.id,
                instrument_id=second_instrument.id,
                identifier_type="ticker",
                external_id="DUP",
                scope="market-a",
                valid_from=date(2026, 1, 5),
                valid_to=date(2026, 1, 15),
            )
            session.add(first_mapping)
            session.flush()
            session.add(adjacent_mapping)
            session.flush()

            with pytest.raises(IntegrityError):
                with session.begin_nested():
                    session.add(conflicting_mapping)
                    session.flush()
    finally:
        if transaction is not None and transaction.is_active:
            transaction.rollback()
        engine.dispose()
