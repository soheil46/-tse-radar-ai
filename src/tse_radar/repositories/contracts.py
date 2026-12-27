from typing import Protocol

from tse_radar.db.models import DatasetHealth, SourceRecord


class SourceRecordRepository(Protocol):
    def save(self, record: SourceRecord) -> SourceRecord: ...


class DatasetHealthRepository(Protocol):
    def save(self, health: DatasetHealth) -> DatasetHealth: ...
