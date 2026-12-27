#!/usr/bin/env python3
"""Read-only, bounded HTTP probes for the Stage 2A candidate URLs."""

from __future__ import annotations

import argparse
import json
import re
import socket
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from email.message import Message
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

REQUEST_TIMEOUT_SECONDS = 20
MAX_ATTEMPTS = 2
RETRY_DELAY_SECONDS = 1
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
SAMPLE_CHARACTERS = 1000
MAX_INSPECTED_NODES = 20_000
REQUEST_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "User-Agent": "Mozilla/5.0 (compatible; Stage2A-EndpointVerification/1.0)",
}
PROBES = (
    {
        "provider": "tsetmc",
        "purpose": "instrument search candidate",
        "url": "https://cdn.tsetmc.com/api/Instrument/GetInstrumentSearch/1",
    },
    {
        "provider": "tsetmc",
        "purpose": "market watch candidate",
        "url": "https://www.tsetmc.com/tsev2/data/MarketWatchInit.aspx",
    },
    {
        "provider": "codal",
        "purpose": "recent disclosure search candidate",
        "url": "https://search.codal.ir/api/search/v2/q?PageNumber=1&PageSize=10",
    },
)
PAGINATION_KEYS = {
    "count",
    "hasmore",
    "hasnext",
    "limit",
    "next",
    "offset",
    "page",
    "pagecount",
    "pagenumber",
    "pagesize",
    "total",
    "totalcount",
    "totalpages",
    "totalrecords",
}
INSTRUMENT_ID_KEYS = {
    "inscode",
    "instrumentcode",
    "instrumentid",
    "instrument_id",
    "securityid",
}
SENSITIVE_HEADERS = {"authorization", "proxy-authenticate", "set-cookie", "set-cookie2"}
SENSITIVE_TEXT_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(
        r'(?i)("?(?:access_token|refresh_token|api[_-]?key|client_secret|password)"?\s*:\s*"?)[^",\s}]+'
    ),
)


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _safe_sample(body: bytes, headers: Message) -> str:
    charset = headers.get_content_charset() or "utf-8"
    text = body.decode(charset, errors="replace")
    text = "".join(char for char in text if char.isprintable() or char in "\r\n\t")
    for pattern in SENSITIVE_TEXT_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text[:SAMPLE_CHARACTERS]


def _inline_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False).replace("`", "\\u0060")


def inspect_structure(body: bytes, content_type: str | None) -> dict[str, Any]:
    """Return bounded JSON shape and candidate fields without asserting a data contract."""
    try:
        document = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {
            "format": "not-json",
            "root_type": None,
            "top_level_keys": [],
            "pagination_candidates": [],
            "instrument_identifier_candidates": [],
        }

    pagination: list[dict[str, Any]] = []
    identifiers: list[dict[str, Any]] = []
    top_level_keys = list(document)[:100] if isinstance(document, dict) else []
    pending: list[tuple[str, Any, int]] = [("$", document, 0)]
    visited = 0

    while pending and visited < MAX_INSPECTED_NODES:
        path, value, depth = pending.pop()
        visited += 1
        if isinstance(value, dict):
            for key, child in list(value.items())[:500]:
                child_path = f"{path}.{key}"
                normalized_key = re.sub(r"[^a-z0-9_]", "", str(key).lower())
                candidate = {"path": child_path, "value": child}
                if normalized_key in PAGINATION_KEYS and len(pagination) < 100:
                    pagination.append(candidate)
                if normalized_key in INSTRUMENT_ID_KEYS and len(identifiers) < 100:
                    identifiers.append(candidate)
                if depth < 20 and isinstance(child, (dict, list)):
                    pending.append((child_path, child, depth + 1))
        elif isinstance(value, list):
            for index, child in enumerate(value[:500]):
                if depth < 20 and isinstance(child, (dict, list)):
                    pending.append((f"{path}[{index}]", child, depth + 1))

    return {
        "format": "json",
        "root_type": type(document).__name__,
        "top_level_keys": [str(key) for key in top_level_keys],
        "pagination_candidates": pagination,
        "instrument_identifier_candidates": identifiers,
        "inspection_truncated": bool(pending) or visited >= MAX_INSPECTED_NODES,
    }


def resolve_dns(host: str) -> dict[str, Any]:
    started_at = utc_now()
    start = time.monotonic()
    try:
        addresses = sorted(
            {result[4][0] for result in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
        )
        return {
            "outcome": "resolved",
            "addresses": addresses[:20],
            "started_at": started_at,
            "duration_seconds": round(time.monotonic() - start, 3),
        }
    except OSError as error:
        return {
            "outcome": "failed",
            "addresses": [],
            "error": f"{type(error).__name__}: {error}",
            "started_at": started_at,
            "duration_seconds": round(time.monotonic() - start, 3),
        }


def _read_bounded(response: Any) -> tuple[bytes, bool]:
    chunks: list[bytes] = []
    total = 0
    while total <= MAX_RESPONSE_BYTES:
        chunk = response.read(min(64 * 1024, MAX_RESPONSE_BYTES + 1 - total))
        if not chunk:
            return b"".join(chunks), True
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)[:MAX_RESPONSE_BYTES], False


def _response_headers(headers: Message) -> dict[str, str]:
    return {
        key: value
        for key, value in headers.items()
        if key.lower() not in SENSITIVE_HEADERS
        and not any(
            sensitive in key.lower()
            for sensitive in ("authorization", "cookie", "token", "secret", "api-key", "apikey")
        )
    }


def _content_length(headers: Message) -> int | None:
    value = headers.get("Content-Length")
    if value is None:
        return None
    try:
        return max(0, int(value))
    except ValueError:
        return None


def _attempt(probe: dict[str, str], attempt_number: int) -> dict[str, Any]:
    parsed_url = urlsplit(probe["url"])
    started_at = utc_now()
    start = time.monotonic()
    dns = resolve_dns(parsed_url.hostname or "")
    request = urllib.request.Request(
        probe["url"],
        headers=REQUEST_HEADERS,
        method="GET",
    )
    result: dict[str, Any] = {
        "attempt": attempt_number,
        "started_at": started_at,
        "timeout_seconds": REQUEST_TIMEOUT_SECONDS,
        "dns": dns,
        "connection_outcome": "not_connected",
        "http_status": None,
        "response_headers": {},
        "content_type": None,
        "response_size_bytes": None,
        "response_bytes_captured": 0,
        "response_size_is_exact": None,
        "response_sample": None,
        "structure": None,
        "error": None,
    }

    try:
        try:
            response = urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            result["connection_outcome"] = "connected"
            headers = response.headers
            content_length = _content_length(headers)
            result.update(
                {
                    "http_status": response.status,
                    "response_headers": _response_headers(headers),
                    "content_type": headers.get("Content-Type"),
                }
            )
            body, complete = _read_bounded(response)
            result.update(
                {
                    "response_size_bytes": (
                        content_length if content_length is not None else len(body)
                    ),
                    "response_bytes_captured": len(body),
                    "response_size_is_exact": content_length is not None or complete,
                    "response_sample": _safe_sample(body, headers),
                    "structure": inspect_structure(
                        body,
                        headers.get("Content-Type"),
                    ),
                }
            )
    except (TimeoutError, urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        result["connection_outcome"] = "failed" if result["http_status"] is None else "connected"
        result["error"] = f"{type(reason).__name__}: {reason}"
    finally:
        result["finished_at"] = utc_now()
        result["duration_seconds"] = round(time.monotonic() - start, 3)
    return result


def probe_endpoint(probe: dict[str, str]) -> dict[str, Any]:
    started_at = utc_now()
    attempts: list[dict[str, Any]] = []
    for attempt_number in range(1, MAX_ATTEMPTS + 1):
        attempt = _attempt(probe, attempt_number)
        attempts.append(attempt)
        status = attempt["http_status"]
        retryable_status = status is not None and 500 <= status <= 599
        retryable_error = attempt["http_status"] is None and attempt["error"] is not None
        if attempt_number == MAX_ATTEMPTS or not (retryable_status or retryable_error):
            break
        time.sleep(RETRY_DELAY_SECONDS)

    final_attempt = attempts[-1]
    return {
        **probe,
        "method": "GET",
        "started_at": started_at,
        "finished_at": final_attempt["finished_at"],
        "duration_seconds": round(
            sum(attempt["duration_seconds"] for attempt in attempts)
            + RETRY_DELAY_SECONDS * (len(attempts) - 1),
            3,
        ),
        "attempts": attempts,
        "http_status": final_attempt["http_status"],
        "content_type": final_attempt["content_type"],
        "response_size_bytes": final_attempt["response_size_bytes"],
        "response_sample": final_attempt["response_sample"],
        "structure": final_attempt["structure"],
    }


def render_report(results: dict[str, Any]) -> str:
    lines = [
        "# Stage 2A live endpoint probe",
        "",
        f"Generated: `{results['generated_at']}`",
        "",
        "Read-only GET probes from a GitHub-hosted Ubuntu runner. HTTP success does not establish "
        "correctness, completeness, pagination behavior, or complete TSETMC instrument coverage.",
        "Only the three listed candidate URLs were requested; "
        "no credentials or user data were sent.",
        "",
    ]

    for probe in results["probes"]:
        final = probe["attempts"][-1]
        response_size = final["response_size_bytes"]
        response_size_note = (
            "(exact)"
            if final["response_size_is_exact"] is True
            else "(captured bytes; exact total unavailable)"
            if response_size is not None
            else "(unavailable; no response body received)"
        )
        response_size_text = response_size if response_size is not None else "not available"
        lines.extend(
            [
                f"## {probe['provider']}: {probe['purpose']}",
                "",
                f"- URL: `{probe['url']}`",
                f"- DNS: `{final['dns']['outcome']}`"
                + (
                    f" ({', '.join(final['dns']['addresses'])})"
                    if final["dns"]["addresses"]
                    else f" — {final['dns'].get('error', 'no address reported')}"
                ),
                f"- Connection: `{final['connection_outcome']}`",
                f"- HTTP status: `{final['http_status']}`",
                f"- Content type: `{final['content_type']}`",
                f"- Response size: `{response_size_text}` bytes {response_size_note}",
                f"- Duration: `{probe['duration_seconds']}` seconds; "
                f"attempts: `{len(probe['attempts'])}`",
                f"- Structure: `{_inline_json(final['structure'])}`",
                f"- Sample: `{_inline_json(final['response_sample'] or '(no response body)')}`",
            ]
        )
        if final["error"]:
            lines.append(f"- Error: `{final['error']}`")
        lines.append("")

    lines.extend(
        [
            "## Interpretation",
            "",
            "The response sample and structure are bounded observations from this run only. "
            "Candidate pagination fields and instrument identifiers require verification against "
            "the endpoint's documented behavior and broader results. A single response cannot "
            "demonstrate complete TSETMC universe coverage. "
            "Provider adapters remain unimplemented.",
            "",
        ]
    )
    return "\n".join(lines)


def run_probes() -> dict[str, Any]:
    started_at = utc_now()
    probes = [probe_endpoint(probe) for probe in PROBES]
    return {
        "schema_version": 1,
        "fixture_label": "live GitHub-hosted-runner probe results",
        "started_at": started_at,
        "generated_at": utc_now(),
        "request_headers": REQUEST_HEADERS,
        "limits": {
            "timeout_seconds_per_attempt": REQUEST_TIMEOUT_SECONDS,
            "maximum_attempts_per_url": MAX_ATTEMPTS,
            "maximum_response_bytes_captured": MAX_RESPONSE_BYTES,
            "sample_characters": SAMPLE_CHARACTERS,
        },
        "probes": probes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("artifacts/stage-2a-live-probes"),
    )
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    results = run_probes()
    (args.output_dir / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (args.output_dir / "report.md").write_text(render_report(results), encoding="utf-8")
    print(f"Wrote probe JSON and Markdown report to {args.output_dir}")


if __name__ == "__main__":
    main()
