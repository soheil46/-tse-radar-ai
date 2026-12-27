import json
from pathlib import Path

from tse_radar.verification.live_probe import inspect_structure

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
