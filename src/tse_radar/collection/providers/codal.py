from collections.abc import AsyncIterator

from tse_radar.collection.contracts import RawRecord


class CodalAdapter:
    source_code = "codal"

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = base_url

    async def collect(self, dataset: str, *, cursor: str | None = None) -> AsyncIterator[RawRecord]:
        raise NotImplementedError(
            "Codal live collection is intentionally not implemented in the foundation stage."
        )
        yield  # pragma: no cover
