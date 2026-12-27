from email.message import Message
from unittest.mock import Mock, patch

from tse_radar.verification import live_probe as probe


def test_dns_uses_actual_url_port() -> None:
    with patch.object(probe.socket, "getaddrinfo", return_value=[(None, None, None, None, ("192.0.2.1", 8443))]) as resolver:
        result = probe.resolve_dns("example.test", 8443)
    resolver.assert_called_once_with("example.test", 8443, type=probe.socket.SOCK_STREAM)
    assert result["outcome"] == "ok"
    assert result["details"] == ["192.0.2.1"]


def test_tcp_failure_blocks_tls_and_http() -> None:
    failed_tcp = {"operation": "tcp", "address": "192.0.2.1", "port": 443, "outcome": "failed", "duration_seconds": 0.1, "error": "TimeoutError"}
    with patch.object(probe, "resolve_dns", return_value={"outcome": "ok", "details": ["192.0.2.1"]}), patch.object(probe, "tcp_phase", return_value=(failed_tcp, None)), patch.object(probe, "tls_phase") as tls, patch.object(probe, "http_phase") as http:
        result = probe.probe_endpoint(probe.PROBES[0])
    tls.assert_not_called()
    http.assert_not_called()
    assert result["tls"][0]["outcome"] == "not_attempted"
    assert result["http"]["outcome"] == "not_attempted"
    assert result["classification"] == "tcp_failure"


def test_tls_failure_blocks_http() -> None:
    raw_socket = Mock()
    tcp_ok = {"operation": "tcp", "address": "192.0.2.1", "port": 443, "outcome": "ok", "duration_seconds": 0.1, "error": None}
    tls_failed = {"operation": "tls", "address": "192.0.2.1", "outcome": "failed", "duration_seconds": 0.1, "error": "SSLError"}
    with patch.object(probe, "resolve_dns", return_value={"outcome": "ok", "details": ["192.0.2.1"]}), patch.object(probe, "tcp_phase", return_value=(tcp_ok, raw_socket)), patch.object(probe, "tls_phase", side_effect=lambda sock, address, host: (sock.close(), (tls_failed, None))[1]), patch.object(probe, "http_phase") as http:
        result = probe.probe_endpoint(probe.PROBES[0])
    http.assert_not_called()
    raw_socket.close.assert_called_once()
    assert result["http"]["outcome"] == "not_attempted"
    assert result["classification"] == "tls_failure"


def test_http_receives_same_tls_socket_and_url() -> None:
    raw_socket, tls_socket = Mock(), Mock()
    tcp_ok = {"operation": "tcp", "address": "192.0.2.1", "port": 443, "outcome": "ok", "duration_seconds": 0.1, "error": None}
    tls_ok = {"operation": "tls", "address": "192.0.2.1", "outcome": "ok", "duration_seconds": 0.1, "details": {"tls_version": "TLSv1.3"}}
    http_ok = {"operation": "http", "outcome": "ok", "http_status": 200, "response_bytes_captured": 1}
    with patch.object(probe, "resolve_dns", return_value={"outcome": "ok", "details": ["192.0.2.1"]}), patch.object(probe, "tcp_phase", return_value=(tcp_ok, raw_socket)), patch.object(probe, "tls_phase", return_value=(tls_ok, tls_socket)), patch.object(probe, "http_phase", return_value=http_ok) as http:
        result = probe.probe_endpoint(probe.PROBES[0])
    http.assert_called_once_with(tls_socket, probe.PROBES[0].url)
    assert result["http"] is http_ok


def test_http_uses_supplied_tls_socket_and_does_not_follow_redirect() -> None:
    tls_socket = Mock()
    headers = Message()
    headers["Content-Type"] = "text/html"
    headers["Content-Length"] = "0"
    headers["Location"] = "https://elsewhere.test/"
    response = Mock(status=302, headers=headers)
    response.read.return_value = b""
    with patch.object(probe.http.client, "HTTPResponse", return_value=response) as response_factory:
        result = probe.http_phase(tls_socket, "https://example.test/old")
    response_factory.assert_called_once_with(tls_socket)
    assert result["http_status"] == 302
    assert result["redirect_location"] == "https://elsewhere.test/"
    assert result["response_bytes_captured"] == 0
    response.begin.assert_called_once()
    tls_socket.close.assert_called_once()
