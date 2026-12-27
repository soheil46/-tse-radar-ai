#!/usr/bin/env python3
"""Read-only, low-frequency network and HTTP probes for public source candidates."""

from __future__ import annotations

import argparse
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import Message
from pathlib import Path
from typing import Any

REQUEST_TIMEOUT_SECONDS = 8
MAX_ATTEMPTS = 1
MAX_RESPONSE_BYTES = 256 * 1024
SAMPLE_CHARACTERS = 500
REQUEST_HEADERS = {
    "Accept": "application/json, text/plain, text/html, */*",
    "User-Agent": "Mozilla/5.0 (compatible; Stage2B-EndpointInvestigation/1.0)",
}


@dataclass(frozen=True)
class Probe:
    provider: str
    purpose: str
    url: str
    support_status: str
    disallowed_for_adapter: str = ""


PROBES = (
    Probe(
        "tsetmc",
        "CDN instrument search",
        "https://cdn.tsetmc.com/api/Instrument/GetInstrumentSearch/%D9%81%D9%88%D9%84%D8%A7%D8%AF",
        "community-candidate",
        "Probe only; endpoint stability and official support are unverified.",
    ),
    Probe(
        "tsetmc",
        "CDN market watch",
        "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch",
        "community-candidate",
        "Probe only; endpoint stability and official support are unverified.",
    ),
    Probe(
        "tsetmc",
        "Legacy market watch",
        "https://www.tsetmc.com/tsev2/data/MarketWatchInit.aspx?h=0&r=0",
        "community-candidate",
        "Probe only; not assumed to be an official or stable contract.",
    ),
    Probe(
        "tsetmc",
        "Legacy historical CSV",
        "https://www.tsetmc.com/tsev2/chart/data/Financial.aspx?i=46348559193224090&t=ph&a=1",
        "community-candidate",
        "Sample InsCode from community references; "
        "do not infer it as a complete instrument contract.",
    ),
    Probe(
        "tsetmc",
        "CDN historical-price list",
        "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/46348559193224090/5",
        "community-candidate",
        "Sample InsCode from community references; do not infer completeness or official support.",
    ),
    Probe(
        "tsetmc",
        "TSE service date index",
        "https://tse.ir/archive/IndicesArchiveDate.json",
        "community-candidate",
        "Test as a public service candidate only.",
    ),
    Probe(
        "codal",
        "Official search interface",
        "https://search.codal.ir/",
        "official-public-site-candidate",
        "Read-only UI probe; no interaction or CAPTCHA bypass.",
    ),
    Probe(
        "codal",
        "Official public search API",
        "https://search.codal.ir/api/search/v2/q?PageNumber=1&PageSize=10",
        "community-visible-read-only-endpoint",
        "No credentials or CAPTCHA bypass; response semantics remain to be verified.",
    ),
)

# These services are intentionally absent from live probes. Reasons are recorded, not bypassed.
EXCLUDED_PAID_OR_UNVERIFIED = (
    {
        "provider": "tsetmc",
        "service": "TsePublicV2 SOAP/WSDL",
        "candidate": "http://service.tsetmc.com/WebService/TsePublicV2.asmx",
        "reason": (
            "community references describe it as paid; legitimacy, licensing, "
            "HTTPS, and access terms are unverified"
        ),
    },
)

SENSITIVE_TEXT_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(
        r'(?i)("?(?:access_token|refresh_token|api[_-]?key|client_secret|password|captcha)"?\s*[:=]\s*"?)[^",\s}&]+'
    ),
)
SENSITIVE_HEADERS = {
    "authorization",
    "proxy-authenticate",
    "set-cookie",
    "set-cookie2",
}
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


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def inspect_structure(body: bytes, content_type: str | None) -> dict[str, Any]:
    """Return bounded JSON shape and candidate fields without asserting a data contract."""
    del content_type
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
    max_inspected_nodes = 20_000

    while pending and visited < max_inspected_nodes:
        path, value, depth = pending.pop()
        visited += 1
        if isinstance(value, dict):
            for key, child in list(value.items())[:500]:
                child_path = f"{path}.{key}"
                normalized_key = re.sub(r"[^a-z0-9_]", "", str(key).lower())
                if normalized_key in PAGINATION_KEYS and len(pagination) < 100:
                    pagination.append({"path": child_path, "value": child})
                if normalized_key in INSTRUMENT_ID_KEYS and len(identifiers) < 100:
                    identifiers.append({"path": child_path, "value": child})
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
        "inspection_truncated": bool(pending) or visited >= max_inspected_nodes,
    }


def timed_call(operation: str, timeout: float, function: Any) -> dict[str, Any]:
    started = utc_now()
    start = time.monotonic()
    try:
        value = function()
        return {
            "outcome": "ok",
            "started_at": started,
            "duration_seconds": round(time.monotonic() - start, 3),
            "details": value,
        }
    except Exception as error:
        reason = getattr(error, "reason", error)
        return {
            "outcome": "failed",
            "started_at": started,
            "duration_seconds": round(time.monotonic() - start, 3),
            "error": f"{type(reason).__name__}: {reason}",
        }


def resolve_dns(host: str) -> dict[str, Any]:
    def resolve() -> list[str]:
        addresses = sorted(
            {
                result[4][0]
                for result in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
                if len(result) >= 5
            }
        )
        return addresses[:20]

    result = timed_call("dns", REQUEST_TIMEOUT_SECONDS, resolve)
    return {"operation": "dns", **result}


def tcp_phase(address: str, port: int = 443) -> dict[str, Any]:
    def connect() -> dict[str, str]:
        sock = socket.create_connection((address, port), timeout=REQUEST_TIMEOUT_SECONDS)
        sock.close()
        return {"address": address, "port": str(port)}

    return {
        "operation": "tcp",
        "address": address,
        **timed_call("tcp", REQUEST_TIMEOUT_SECONDS, connect),
    }


def tls_phase(address: str, hostname: str) -> dict[str, Any]:
    def handshake() -> dict[str, Any]:
        context = ssl.create_default_context()
        with socket.create_connection((address, 443), timeout=REQUEST_TIMEOUT_SECONDS) as sock:
            with context.wrap_socket(sock, server_hostname=hostname) as tls:
                certificate = tls.getpeercert()
                return {
                    "tls_version": tls.version(),
                    "cipher": tls.cipher()[0] if tls.cipher() else None,
                    "certificate_subject": certificate.get("subject"),
                }

    return {
        "operation": "tls",
        "address": address,
        **timed_call("tls", REQUEST_TIMEOUT_SECONDS, handshake),
    }


def _safe_sample(body: bytes, headers: Message) -> str:
    charset = headers.get_content_charset() or "utf-8"
    text = body.decode(charset, errors="replace")
    text = "".join(char for char in text if char.isprintable() or char in "\r\n\t")
    for pattern in SENSITIVE_TEXT_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text[:SAMPLE_CHARACTERS]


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


def http_phase(url: str) -> dict[str, Any]:
    started = utc_now()
    start = time.monotonic()
    request = urllib.request.Request(url, headers=REQUEST_HEADERS, method="GET")
    result: dict[str, Any] = {
        "operation": "http",
        "outcome": "not_started",
        "started_at": started,
        "duration_seconds": 0.0,
        "http_status": None,
        "content_type": None,
        "response_size_bytes": None,
        "response_bytes_captured": 0,
        "response_size_is_exact": None,
        "response_headers": {},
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
            headers = response.headers
            content_length = _content_length(headers)
            body = response.read(MAX_RESPONSE_BYTES + 1)
            complete = len(body) <= MAX_RESPONSE_BYTES
            captured = body[:MAX_RESPONSE_BYTES]
            content_type = headers.get("Content-Type")
            result.update(
                {
                    "outcome": "ok",
                    "http_status": response.status,
                    "content_type": content_type,
                    "response_size_bytes": content_length
                    if content_length is not None
                    else len(captured),
                    "response_bytes_captured": len(captured),
                    "response_size_is_exact": content_length is not None or complete,
                    "response_headers": _response_headers(headers),
                    "response_sample": _safe_sample(captured, headers),
                    "structure": inspect_structure(captured, content_type),
                }
            )
    except (TimeoutError, urllib.error.URLError, ssl.SSLError, OSError) as error:
        reason = getattr(error, "reason", error)
        result.update(
            {
                "outcome": "failed",
                "error": f"{type(reason).__name__}: {reason}",
            }
        )
    finally:
        result["duration_seconds"] = round(time.monotonic() - start, 3)
    return result


def classify_endpoint(
    dns: dict[str, Any], tcp: list[dict[str, Any]], tls: list[dict[str, Any]], http: dict[str, Any]
) -> str:
    if dns["outcome"] == "failed":
        return "dns_failure"
    if tcp and all(phase["outcome"] == "failed" for phase in tcp):
        return "tcp_failure"
    if tls and all(phase["outcome"] == "failed" for phase in tls):
        return "tls_failure"
    status = http["http_status"]
    if status == 429:
        return "rate_limited"
    if status is not None and status >= 500:
        return "http_server_error"
    if status is not None and status in {401, 403}:
        return "http_access_or_waf_block"
    if status is not None and status >= 400:
        return "http_error"
    if status is not None and status < 400:
        if http["response_bytes_captured"] == 0:
            return "empty_success_response"
        return "http_success"
    if http["outcome"] == "failed":
        return "network_or_http_timeout"
    return "no_observation"


def probe_endpoint(probe: Probe) -> dict[str, Any]:
    parsed = urllib.parse.urlsplit(probe.url)
    hostname = parsed.hostname or ""
    dns = resolve_dns(hostname)
    tcp: list[dict[str, Any]] = []
    tls: list[dict[str, Any]] = []
    addresses: list[str] = []
    if dns["outcome"] == "ok":
        addresses = dns["details"]
        if addresses:
            for address in addresses:
                tcp.append(tcp_phase(address, parsed.port or 443))
                if parsed.scheme == "https":
                    tls.append(tls_phase(address, hostname))
    http = http_phase(probe.url)
    return {
        "provider": probe.provider,
        "purpose": probe.purpose,
        "url": probe.url,
        "support_status": probe.support_status,
        "disallowed_for_adapter": probe.disallowed_for_adapter,
        "method": "GET",
        "attempts": MAX_ATTEMPTS,
        "dns": dns,
        "tcp": tcp,
        "tls": tls,
        "http": http,
        "classification": classify_endpoint(dns, tcp, tls, http),
    }


def render_report(results: dict[str, Any]) -> str:
    lines = [
        "# Stage 2B live data-source probe",
        "",
        f"Generated: `{results['generated_at']}`",
        "",
        "Read-only, single-attempt GET probes from a GitHub-hosted Ubuntu runner.",
        "No authentication, CAPTCHA bypass, credential use, retry loop, "
        "or paid service access is attempted.",
        "",
    ]
    for probe in results["probes"]:
        dns = probe["dns"]
        lines.extend(
            [
                f"## {probe['provider']}: {probe['purpose']}",
                "",
                f"- URL: `{probe['url']}`",
                f"- Support status: `{probe['support_status']}`",
                "- Adapter use: "
                f"`{probe['disallowed_for_adapter'] or 'Not excluded by this probe'}`",
                f"- Classification: `{probe['classification']}`",
                f"- DNS: outcome=`{dns['outcome']}` "
                f"duration=`{dns['duration_seconds']}`s "
                f"addresses=`{dns['details'] if dns['outcome'] == 'ok' else []}`",
            ]
        )
        for phase in probe["tcp"]:
            lines.append(
                f"- TCP: address=`{phase['address']}` "
                f"outcome=`{phase['outcome']}` duration=`{phase['duration_seconds']}`s"
                + (f" error=`{phase['error']}`" if phase["outcome"] == "failed" else "")
            )
        for phase in probe["tls"]:
            lines.append(
                f"- TLS: address=`{phase['address']}` "
                f"outcome=`{phase['outcome']}` duration=`{phase['duration_seconds']}`s"
                + (
                    f" details=`{phase['details']}`"
                    if phase["outcome"] == "ok"
                    else f" error=`{phase['error']}`"
                )
            )
        http = probe["http"]
        sample = (
            json.dumps(http["response_sample"], ensure_ascii=False)
            if http["response_sample"] is not None
            else "(no response body)"
        )
        lines.extend(
            [
                f"- HTTP: outcome=`{http['outcome']}` status=`{http['http_status']}` "
                f"duration=`{http['duration_seconds']}`s",
                f"- Content type: `{http['content_type']}`",
                f"- Response size: `{http['response_size_bytes']}` bytes "
                "(captured "
                f"`{http['response_bytes_captured']}`, "
                f"exact=`{http['response_size_is_exact']}`)",
                f"- Sample: `{sample}`",
            ]
        )
        if http["error"]:
            lines.append(f"- HTTP/network error: `{http['error']}`")
        lines.append("")

    lines.extend(
        [
            "## Excluded paid or unverified services",
            "",
        ]
    )
    for excluded in results["excluded_paid_or_unverified"]:
        lines.append(
            f"- `{excluded['provider']}` / `{excluded['service']}`: `{excluded['reason']}` "
            f"(candidate `{excluded['candidate']}` was not requested)"
        )
    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "A timeout or failure at any layer is evidence only for this runner and time. "
            "It does not establish provider availability from another network.",
        ]
    )
    return "\n".join(lines)


def run_probes() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "fixture_label": "live GitHub-hosted-runner Stage 2B probe results",
        "generated_at": utc_now(),
        "request_headers": REQUEST_HEADERS,
        "limits": {
            "timeout_seconds_per_attempt": REQUEST_TIMEOUT_SECONDS,
            "maximum_attempts_per_url": MAX_ATTEMPTS,
            "maximum_response_bytes_captured": MAX_RESPONSE_BYTES,
            "sample_characters": SAMPLE_CHARACTERS,
        },
        "probes": [probe_endpoint(probe) for probe in PROBES],
        "excluded_paid_or_unverified": EXCLUDED_PAID_OR_UNVERIFIED,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("artifacts/stage-2b-live-probes"),
    )
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    results = run_probes()
    (args.output_dir / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    (args.output_dir / "report.md").write_text(render_report(results), encoding="utf-8")
    print(f"Wrote Stage 2B probe JSON and report to {args.output_dir}")


if __name__ == "__main__":
    main()
