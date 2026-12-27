import pytest

from tse_radar.collection.providers.codal import CodalAdapter
from tse_radar.collection.providers.tsetmc import TsetmcAdapter


@pytest.mark.parametrize(
    ("adapter_type", "source_code"),
    [(TsetmcAdapter, "tsetmc"), (CodalAdapter, "codal")],
)
def test_adapters_are_explicit_scaffolds(adapter_type: type, source_code: str) -> None:
    adapter = adapter_type()
    assert adapter.source_code == source_code
    with pytest.raises(NotImplementedError, match="intentionally not implemented"):
        awaitable = adapter.collect("daily")
        import asyncio

        asyncio.run(awaitable.__anext__())
