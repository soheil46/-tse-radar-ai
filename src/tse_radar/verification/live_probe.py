#!/usr/bin/env python3
"""Read-only, low-frequency network and HTTP probes for public source candidates."""
from __future__ import annotations

import argparse
import http.client
import json
import re
import socket
import ssl
import time
import urllib.parse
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
    Probe("tsetmc", "CDN instrument search", "https://cdn.tsetmc.com/api/Instrument/GetInstrumentSearch/%D9%81%D9%88%D9%84%D8%A7%D8%AF", "community-candidate", "Probe only; endpoint stability and official support are unverified."),
    Probe("tsetmc", "CDN market watch", "https://cdn.tsetmc.com/api/ClosingPrice/GetMarketWatch", "community-candidate", "Probe only; endpoint stability and official support are unverified."),
    Probe("tsetmc", "Legacy market watch", "https://www.tsetmc.com/tsev2/data/MarketWatchInit.aspx?h=0&r=0", "community-candidate", "Probe only; not assumed to be an official or stable contract."),
    Probe("tsetmc", "Legacy historical CSV", "https://www.tsetmc.com/tsev2/chart/data/Financial.aspx?i=46348559193224090&t=ph&a=1", "community-candidate", "Sample InsCode from community references; do not infer it as a complete instrument contract."),
    Probe("tsetmc", "CDN historical-price list", "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/46348559193224090/5", "community-candidate", "Sample InsCode from community references; do not infer completeness or official support."),
    Probe("tsetmc", "TSE service date index", "https://tse.ir/archive/IndicesArchiveDate.json", "community-candidate", "Test as a public service candidate only."),
    Probe("codal", "Official search interface", "https://search.codal.ir/", "official-public-site-candidate", "Read-only UI probe; no interaction or CAPTCHA bypass."),
    Probe("codal", "Official public search API", "https://search.codal.ir/api/search/v2/q?PageNumber=1&PageSize=10", "community-visible-read-only-endpoint", "No credentials or CAPTCHA bypass; response semantics remain to be verified."),
)
EXCLUDED_PAID_OR_UNVERIFIED = ({"provider": "tsetmc", "service": "TsePublicV2 SOAP/WSDL", "candidate": "http://service.tsetmc.com/WebService/TsePublicV2.asmx", "reason": "community references describe it as paid; legitimacy, licensing, HTTPS, and access terms are unverified"},)
SENSITIVE_TEXT_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r'(?i)("?(?:access_token|refresh_token|api[_-]?key|client_secret|password|captcha)"?\s*[:=]\s*"?)[^",\s}&]+'),
)
SENSITIVE_HEADERS = {"authorization", "proxy-authenticate", "set-cookie", "set-cookie2"}
PAGINATION_KEYS = {"count", "hasmore", "hasnext", "limit", "next", "offset", "page", "pagecount", "pagenumber", "pagesize", "total", "totalcount", "totalpages", "totalrecords"}
INSTRUMENT_ID_KEYS = {"inscode", "instrumentcode", "instrumentid", "instrument_id", "securityid"}

def utc_now() -> str:
    return datetime.now(UTC).isoformat()

def inspect_structure(body: bytes, content_type: str | None) -> dict[str, Any]:
    del content_type
    try:
        document = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"format": "not-json", "root_type": None, "top_level_keys": [], "pagination_candidates": [], "instrument_identifier_candidates": []}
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
    return {"format": "json", "root_type": type(document).__name__, "top_level_keys": [str(key) for key in top_level_keys], "pagination_candidates": pagination, "instrument_identifier_candidates": identifiers, "inspection_truncated": bool(pending) or visited >= max_inspected_nodes}

def timed_call(function: Any) -> dict[str, Any]:
    started = utc_now(); start = time.monotonic()
    try:
        details = function()
        return {"outcome": "ok", "started_at": started, "duration_seconds": round(time.monotonic() - start, 3), "details": details}
    except Exception as error:
        reason = getattr(error, "reason", error)
        return {"outcome": "failed", "started_at": started, "duration_seconds": round(time.monotonic() - start, 3), "error": f"{type(reason).__name__}: {reason}"}

def resolve_dns(host: str, port: int = 443) -> dict[str, Any]:
    def resolve() -> list[str]:
        return sorted({item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM) if len(item) >= 5})[:20]
    return {"operation": "dns", **timed_call(resolve)}

def tcp_phase(address: str, port: int = 443) -> tuple[dict[str, Any], socket.socket | None]:
    started = utc_now(); start = time.monotonic(); sock = None
    try:
        sock = socket.create_connection((address, port), timeout=REQUEST_TIMEOUT_SECONDS)
        sock.settimeout(REQUEST_TIMEOUT_SECONDS)
        return ({"operation": "tcp", "address": address, "port": port, "outcome": "ok", "started_at": started, "duration_seconds": round(time.monotonic() - start, 3), "error": None}, sock)
    except OSError as error:
        if sock is not None: sock.close()
        return ({"operation": "tcp", "address": address, "port": port, "outcome": "failed", "started_at": started, "duration_seconds": round(time.monotonic() - start, 3), "error": f"{type(error).__name__}: {error}"}, None)

def tls_phase(sock: socket.socket, address: str, hostname: str) -> tuple[dict[str, Any], ssl.SSLSocket | None]:
    started = utc_now(); start = time.monotonic()
    try:
        context = ssl.create_default_context()
        tls_sock = context.wrap_socket(sock, server_hostname=hostname)
        tls_sock.settimeout(REQUEST_TIMEOUT_SECONDS)
        certificate = tls_sock.getpeercert()
        details = {"tls_version": tls_sock.version(), "cipher": tls_sock.cipher()[0] if tls_sock.cipher() else None, "certificate_subject": certificate.get("subject")}
        return ({"operation": "tls", "address": address, "outcome": "ok", "started_at": started, "duration_seconds": round(time.monotonic() - start, 3), "details": details, "error": None}, tls_sock)
    except (OSError, ssl.SSLError) as error:
        try: sock.close()
        except OSError: pass
        return ({"operation": "tls", "address": address, "outcome": "failed", "started_at": started, "duration_seconds": round(time.monotonic() - start, 3), "details": None, "error": f"{type(error).__name__}: {error}"}, None)

def _safe_sample(body: bytes, headers: Message) -> str:
    text = body.decode(headers.get_content_charset() or "utf-8", errors="replace")
    text = "".join(char for char in text if char.isprintable() or char in "\r\n\t")
    for pattern in SENSITIVE_TEXT_PATTERNS: text = pattern.sub("[REDACTED]", text)
    return text[:SAMPLE_CHARACTERS]

def _response_headers(headers: Message) -> dict[str, str]:
    return {key: value for key, value in headers.items() if key.lower() not in SENSITIVE_HEADERS and not any(s in key.lower() for s in ("authorization", "cookie", "token", "secret", "api-key", "apikey"))}

def _content_length(headers: Message) -> int | None:
    value = headers.get("Content-Length")
    try: return max(0, int(value)) if value is not None else None
    except ValueError: return None

def http_phase(tls_sock: ssl.SSLSocket, url: str) -> dict[str, Any]:
    parsed = urllib.parse.urlsplit(url)
    started = utc_now(); start = time.monotonic()
    result: dict[str, Any] = {"operation": "http", "outcome": "not_started", "started_at": started, "duration_seconds": 0.0, "http_status": None, "content_type": None, "response_size_bytes": None, "response_bytes_captured": 0, "response_size_is_exact": None, "response_headers": {}, "response_sample": None, "structure": None, "error": None, "redirect_location": None}
    try:
        path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        request_lines = [f"GET {path} HTTP/1.1", f"Host: {parsed.netloc}", "Connection: close"]
        request_lines.extend(f"{key}: {value}" for key, value in REQUEST_HEADERS.items())
        tls_sock.sendall(("\r\n".join(request_lines) + "\r\n\r\n").encode("ascii"))
        response = http.client.HTTPResponse(tls_sock)
        response.begin()
        headers = response.headers
        body = response.read(MAX_RESPONSE_BYTES + 1)
        complete = len(body) <= MAX_RESPONSE_BYTES
        captured = body[:MAX_RESPONSE_BYTES]
        content_type = headers.get("Content-Type")
        result.update({"outcome": "ok", "http_status": response.status, "content_type": content_type, "response_size_bytes": _content_length(headers) if _content_length(headers) is not None else len(captured), "response_bytes_captured": len(captured), "response_size_is_exact": _content_length(headers) is not None or complete, "response_headers": _response_headers(headers), "response_sample": _safe_sample(captured, headers), "structure": inspect_structure(captured, content_type), "redirect_location": headers.get("Location") if response.status in {301, 302, 303, 307, 308} else None})
    except (TimeoutError, OSError, ssl.SSLError, http.client.HTTPException) as error:
        result.update({"outcome": "failed", "error": f"{type(error).__name__}: {error}"})
    finally:
        result["duration_seconds"] = round(time.monotonic() - start, 3)
        try: tls_sock.close()
        except OSError: pass
    return result

def _not_attempted(operation: str, address: str | None = None, reason: str = "prerequisite_failed") -> dict[str, Any]:
    item = {"operation": operation, "outcome": "not_attempted", "reason": reason, "duration_seconds": 0.0}
    if address is not None: item["address"] = address
    return item

def classify_endpoint(dns: dict[str, Any], tcp: list[dict[str, Any]], tls: list[dict[str, Any]], http: dict[str, Any]) -> str:
    if dns["outcome"] == "failed": return "dns_failure"
    if tcp and all(p["outcome"] == "failed" for p in tcp): return "tcp_failure"
    attempted_tls = [p for p in tls if p["outcome"] != "not_attempted"]
    if attempted_tls and all(p["outcome"] == "failed" for p in attempted_tls) and http["outcome"] == "not_attempted": return "tls_failure"
    status = http.get("http_status")
    if status == 429: return "rate_limited"
    if status is not None and status >= 500: return "http_server_error"
    if status in {401, 403}: return "http_access_or_waf_block"
    if status is not None and status >= 400: return "http_error"
    if status is not None and status < 400: return "empty_success_response" if http["response_bytes_captured"] == 0 else "http_success"
    if http["outcome"] == "failed": return "network_or_http_timeout"
    return "no_observation"

def probe_endpoint(probe: Probe) -> dict[str, Any]:
    parsed = urllib.parse.urlsplit(probe.url); hostname = parsed.hostname or ""; port = parsed.port or (443 if parsed.scheme == "https" else 80)
    dns = resolve_dns(hostname, port); tcp: list[dict[str, Any]] = []; tls: list[dict[str, Any]] = []; http = _not_attempted("http", reason="no_successful_tls_connection")
    if dns["outcome"] == "ok":
        addresses = dns["details"]
        for address in addresses:
            tcp_result, raw_sock = tcp_phase(address, port); tcp.append(tcp_result)
            if raw_sock is None:
                tls.append(_not_attempted("tls", address, "blocked_by_tcp_failure")); continue
            if parsed.scheme != "https":
                raw_sock.close(); tls.append(_not_attempted("tls", address, "not_https")); continue
            tls_result, tls_sock = tls_phase(raw_sock, address, hostname); tls.append(tls_result)
            if tls_sock is not None:
                if http["outcome"] == "not_attempted":
                    http = http_phase(tls_sock, probe.url)
                else:
                    tls_sock.close()
        if not addresses: http = _not_attempted("http", reason="dns_returned_no_addresses")
    else:
        tcp = [_not_attempted("tcp", reason="blocked_by_dns_failure")]
        tls = [_not_attempted("tls", reason="blocked_by_dns_failure")]
        http = _not_attempted("http", reason="blocked_by_dns_failure")
    return {"provider": probe.provider, "purpose": probe.purpose, "url": probe.url, "support_status": probe.support_status, "disallowed_for_adapter": probe.disallowed_for_adapter, "method": "GET", "attempts": MAX_ATTEMPTS, "dns": dns, "tcp": tcp, "tls": tls, "http": http, "classification": classify_endpoint(dns, tcp, tls, http)}

def render_report(results: dict[str, Any]) -> str:
    lines = ["# Stage 2B live data-source probe", "", f"Generated: `{results['generated_at']}`", "", "Read-only, single-attempt GET probes from a GitHub-hosted Ubuntu runner.", "No authentication, CAPTCHA bypass, credential use, retry loop, or paid service access is attempted.", ""]
    for probe in results["probes"]:
        dns = probe["dns"]; lines.extend([f"## {probe['provider']}: {probe['purpose']}", "", f"- URL: `{probe['url']}`", f"- Support status: `{probe['support_status']}`", f"- Adapter use: `{probe['disallowed_for_adapter']}`", f"- Classification: `{probe['classification']}`", f"- DNS: outcome=`{dns['outcome']}` duration=`{dns['duration_seconds']}`s addresses=`{dns.get('details', [])}`"])
        for phase in probe["tcp"]: lines.append(f"- TCP: address=`{phase.get('address')}` outcome=`{phase['outcome']}` duration=`{phase.get('duration_seconds', 0)}`s error=`{phase.get('error')}`")
        for phase in probe["tls"]: lines.append(f"- TLS: address=`{phase.get('address')}` outcome=`{phase['outcome']}` duration=`{phase.get('duration_seconds', 0)}`s details=`{phase.get('details')}` error=`{phase.get('error')}` reason=`{phase.get('reason')}`")
        http = probe["http"]; sample = json.dumps(http["response_sample"], ensure_ascii=False) if http.get("response_sample") is not None else "(no response body)"
        lines.extend([f"- HTTP: outcome=`{http['outcome']}` status=`{http.get('http_status')}` duration=`{http.get('duration_seconds', 0)}`s", f"- Content type: `{http.get('content_type')}`", f"- Response size: `{http.get('response_size_bytes')}` bytes (captured `{http.get('response_bytes_captured', 0)}`, exact=`{http.get('response_size_is_exact')}`)", f"- Sample: `{sample}`"])
        if http.get("redirect_location"): lines.append(f"- Redirect location (not followed): `{http['redirect_location']}`")
        if http.get("error"): lines.append(f"- HTTP/network error: `{http['error']}`")
        lines.append("")
    lines.extend(["## Excluded paid or unverified services", ""])
    for item in results["excluded_paid_or_unverified"]: lines.append(f"- `{item['provider']}` / `{item['service']}`: `{item['reason']}` (candidate `{item['candidate']}` was not requested)")
    lines.extend(["", "## Interpretation", "", "A timeout or failure at any layer is evidence only for this runner and time. It does not establish provider availability from another network."])
    return "\n".join(lines)

def run_probes() -> dict[str, Any]:
    return {"schema_version": 3, "fixture_label": "live GitHub-hosted-runner Stage 2B probe results", "generated_at": utc_now(), "request_headers": REQUEST_HEADERS, "limits": {"timeout_seconds_per_attempt": REQUEST_TIMEOUT_SECONDS, "maximum_attempts_per_url": MAX_ATTEMPTS, "maximum_response_bytes_captured": MAX_RESPONSE_BYTES, "sample_characters": SAMPLE_CHARACTERS}, "probes": [probe_endpoint(probe) for probe in PROBES], "excluded_paid_or_unverified": EXCLUDED_PAID_OR_UNVERIFIED}

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--output-dir", type=Path, default=Path("artifacts/stage-2b-live-probes")); args = parser.parse_args(); args.output_dir.mkdir(parents=True, exist_ok=True); results = run_probes()
    (args.output_dir / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    (args.output_dir / "report.md").write_text(render_report(results), encoding="utf-8")
    print(f"Wrote Stage 2B probe JSON and report to {args.output_dir}")

if __name__ == "__main__": main()
