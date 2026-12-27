import json
from pathlib import Path

from tse_radar.verification.live_probe import (
    EXCLUDED_PAID_OR_UNVERIFIED,
    PROBES,
    classify_endpoint,
    inspect_structure,
)

FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "stage2a_probe_response_examples.json"


def test_synthetic_fixture_identifies_candidate_pagination_and_instrument_fields() -> None:
    fixture = json.loads(FIXTURE_PATH.read_text())
    assert fixture["fixture_label"].startswith("synthetic parser examples")

    for example in fixture["responses"]:
        encoded_body = json.dumps(example["body"]).encode()
        structure = inspect_structure(encoded_body, example["content_type"])
        pagination_keys = {
            field["path"].rsplit(".", maxsplit=1)[-1]
            for field in structure["pagination_candidates"]
        }
        identifier_keys = {
            field["path"].rsplit(".", maxsplit=1)[-1]
            for field in structure["instrument_identifier_candidates"]
        }

        assert structure["format"] == "json"
        assert example["expected_identifier_key"] in identifier_keys
        assert set(example["expected_pagination_keys"]) <= pagination_keys


def test_non_json_response_is_reported_without_inventing_structure() -> None:
    structure = inspect_structure(b"<html>not JSON</html>", "text/html")

    assert structure == {
        "format": "not-json",
        "root_type": None,
        "top_level_keys": [],
        "pagination_candidates": [],
        "instrument_identifier_candidates": [],
    }


def test_allowlist_is_explicit_and_contains_no_paid_service() -> None:
    assert len(PROBES) == 8
    urls = {probe.url for probe in PROBES}
    assert "http://service.tsetmc.com/WebService/TsePublicV2.asmx" not in urls
    assert EXCLUDED_PAID_OR_UNVERIFIED


def test_classification_distinguishes_network_and_http_failures() -> None:
    dns_failed = {"outcome": "failed"}
    tcp_failed = [{"outcome": "failed"}]
    tls_failed = [{"outcome": "failed"}]
    http_failed = {"outcome": "failed", "http_status": None, "response_bytes_captured": 0}

    assert classify_endpoint(dns_failed, [], [], http_failed) == "dns_failure"
    assert classify_endpoint({"outcome": "ok"}, tcp_failed, [], http_failed) == "tcp_failure"
    assert (
        classify_endpoint(
            {"outcome": "ok"},
            [{"outcome": "ok"}],
            tls_failed,
            http_failed,
        )
        == "tls_failure"
    )
    assert (
        classify_endpoint(
            {"outcome": "ok"},
            [{"outcome": "ok"}],
            [{"outcome": "ok"}],
            {"outcome": "ok", "http_status": 429, "response_bytes_captured": 10},
        )
        == "rate_limited"
    )
    assert (
        classify_endpoint(
            {"outcome": "ok"},
            [{"outcome": "ok"}],
            [{"outcome": "ok"}],
            {"outcome": "ok", "http_status": 200, "response_bytes_captured": 0},
        )
        == "empty_success_response"
    )
