import json
from pathlib import Path

import pytest

from tse_radar.collection.providers.codal import CodalAdapter
from tse_radar.collection.providers.tsetmc import TsetmcAdapter


def test_live_endpoint_fixture_does_not_claim_unverified_http_responses() -> None:
    fixture_path = (
        Path(__file__).parents[1] / "fixtures" / "live_endpoint_verification_stage2a.json"
    )
    evidence = json.loads(fixture_path.read_text())

    assert "DNS failures only" in evidence["fixture_label"]
    assert {probe["provider"] for probe in evidence["probes"]} == {"tsetmc", "codal"}
    for probe in evidence["probes"]:
        assert probe["method"] == "GET"
        assert probe["attempts"]
        assert probe["http_status"] is None
        assert probe["content_type"] is None
        assert probe["response_sample"] is None
        assert all(
            "No address associated with hostname" in attempt["error"]
            for attempt in probe["attempts"]
        )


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
