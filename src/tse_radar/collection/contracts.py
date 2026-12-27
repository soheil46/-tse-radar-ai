from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class RawRecord:
    dataset: str
    payload: dict[str, Any]
    external_key: str | None = None
    observed_at: datetime | None = None


class ProviderAdapter(Protocol):
    source_code: str

    async def collect(self, dataset: str, *, cursor: str | None = None) -> AsyncIterator[RawRecord]:
        """Yield untrusted source records; validation happens before normalization."""
        ...
