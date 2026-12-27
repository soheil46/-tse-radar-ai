from datetime import datetime, timedelta

from tse_radar.domain.status import DatasetStatus


def classify_dataset_status(
    *,
    now: datetime,
    latest_data_at: datetime | None,
    last_success_at: datetime | None,
    max_age: timedelta,
    has_unreliable_records: bool = False,
) -> DatasetStatus:
    if max_age <= timedelta(0):
        raise ValueError("max_age must be positive")

    timestamps = (now, latest_data_at, last_success_at)
    if any(value is not None and value.utcoffset() is None for value in timestamps):
        raise ValueError("dataset timestamps must be timezone-aware")

    if has_unreliable_records:
        return DatasetStatus.UNRELIABLE
    if any(value is not None and value > now for value in timestamps[1:]):
        return DatasetStatus.UNRELIABLE
    if latest_data_at is None:
        return DatasetStatus.MISSING if last_success_at is not None else DatasetStatus.UNKNOWN
    if now - latest_data_at > max_age:
        return DatasetStatus.STALE
    return DatasetStatus.FRESH
