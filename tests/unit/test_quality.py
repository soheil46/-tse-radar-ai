from datetime import UTC, datetime, timedelta

import pytest

from tse_radar.domain.status import DatasetStatus
from tse_radar.validation.quality import classify_dataset_status

NOW = datetime(2026, 1, 2, tzinfo=UTC)
MAX_AGE = timedelta(hours=24)


@pytest.mark.parametrize(
    ("latest_data_at", "last_success_at", "unreliable", "expected"),
    [
        (None, None, False, DatasetStatus.UNKNOWN),
        (None, NOW, False, DatasetStatus.MISSING),
        (NOW - timedelta(hours=25), NOW, False, DatasetStatus.STALE),
        (NOW - timedelta(hours=24), NOW, False, DatasetStatus.FRESH),
        (NOW, NOW, True, DatasetStatus.UNRELIABLE),
        (NOW + timedelta(seconds=1), NOW, False, DatasetStatus.UNRELIABLE),
    ],
)
def test_classifies_dataset_quality(
    latest_data_at: datetime | None,
    last_success_at: datetime | None,
    unreliable: bool,
    expected: DatasetStatus,
) -> None:
    assert (
        classify_dataset_status(
            now=NOW,
            latest_data_at=latest_data_at,
            last_success_at=last_success_at,
            max_age=MAX_AGE,
            has_unreliable_records=unreliable,
        )
        == expected
    )


def test_rejects_naive_timestamps() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        classify_dataset_status(
            now=datetime(2026, 1, 2),
            latest_data_at=None,
            last_success_at=None,
            max_age=MAX_AGE,
        )


def test_rejects_nonpositive_freshness_window() -> None:
    with pytest.raises(ValueError, match="positive"):
        classify_dataset_status(
            now=NOW,
            latest_data_at=None,
            last_success_at=None,
            max_age=timedelta(0),
        )
