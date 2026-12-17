from __future__ import annotations

import os
import socket
import ssl
import time
from unittest.mock import Mock, patch

import httpcore
import pytest

from backend.webhook_transport import (
    MAX_RESPONSE_BYTES, PinnedNetworkBackend, WebhookSecurityError,
    post_webhook, public_address, resolve_addresses, validate_endpoint,
)


PUBLIC_IP = "8.8.8.8"
ENDPOINT = "https://hooks.example.com/path?event=1"


def dns_answer(address: str):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, 443))


class FakeStream:
    def __init__(self, response: bytes = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK",
                 peer: tuple = (PUBLIC_IP, 443)):
        self.response, self.peer = response, peer
        self.writes = []
        self.closed = False
        self.sni = None
        self.ssl_context = None
        self.timeouts = []

    def read(self, max_bytes, timeout=None):
        self.timeouts.append(timeout)
        part, self.response = self.response[:max_bytes], self.response[max_bytes:]
        return part

    def write(self, buffer, timeout=None):
        self.timeouts.append(timeout)
        self.writes.append(buffer)

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.ssl_context, self.sni = ssl_context, server_hostname
        self.timeouts.append(timeout)
        return self

    def close(self):
        self.closed = True

    def get_extra_info(self, name):
        return self.peer if name == "server_addr" else None


@pytest.mark.parametrize("endpoint", [
    "http://hooks.example.com", "https://user:secret@hooks.example.com", "https://hooks.example.com/#fragment",
    "https://localhost", "https://LOCALHOST./", "https://x.local", "https://x.internal", "https://x.localhost",
    "https://127.0.0.1", "https://10.0.0.1", "https://169.254.169.254/latest/meta-data",
    "https://100.64.0.1", "https://224.0.0.1", "https://[::1]", "https://[::ffff:8.8.8.8]",
    "https://[2002:0808:0808::1]", "https://[64:ff9b::7f00:1]", "https://hooks.example.com:0/",
    "https://hooks.example.com:65536/", "https://hooks.example.com/\nheader",
])
def test_unsafe_endpoints_are_rejected(endpoint):
    with pytest.raises(WebhookSecurityError):
        validate_endpoint(endpoint)


@pytest.mark.parametrize("address", ["192.0.2.1", "0.0.0.0", "240.0.0.1", "fe80::1", "2606:4700:4700::1111%en0"])
def test_non_public_and_scoped_addresses_are_rejected(address):
    with pytest.raises(WebhookSecurityError):
        public_address(address)


def test_all_dns_answers_must_be_public():
    with patch("backend.webhook_transport.socket.getaddrinfo", return_value=[dns_answer(PUBLIC_IP), dns_answer("10.1.1.1")]):
        with pytest.raises(WebhookSecurityError, match="ENDPOINT_ADDRESS_BLOCKED"):
            resolve_addresses("hooks.example.com", 443)
    with patch("backend.webhook_transport.socket.getaddrinfo", return_value=[]):
        with pytest.raises(WebhookSecurityError, match="ENDPOINT_DNS_EMPTY"):
            resolve_addresses("hooks.example.com", 443)


def test_pinned_destination_preserves_sni_host_and_verified_tls_without_proxy():
    stream = FakeStream()
    with patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:8888", "ALL_PROXY": "http://10.0.0.1:80"}), patch(
        "backend.webhook_transport.socket.getaddrinfo", side_effect=[
            [dns_answer(PUBLIC_IP)], [dns_answer("127.0.0.1")],
        ],
    ) as dns, patch.object(httpcore.SyncBackend, "connect_tcp", return_value=stream) as connect:
        response = post_webhook(ENDPOINT, b'{"event":1}', {"Content-Type": "application/json"}, 5)
    assert dns.call_count == 1
    assert connect.call_args.args == (PUBLIC_IP, 443)
    assert stream.sni == "hooks.example.com"
    assert stream.ssl_context.verify_mode == ssl.CERT_REQUIRED
    assert stream.ssl_context.check_hostname
    request = b"".join(stream.writes)
    assert b"Host: hooks.example.com\r\n" in request
    assert b"POST /path?event=1 HTTP/1.1" in request
    assert request.endswith(b'{"event":1}')
    assert response.content == b"OK"
    assert response.connected_address == PUBLIC_IP
    assert stream.closed
    assert all(0 < timeout <= 5 for timeout in stream.timeouts)


@pytest.mark.parametrize("peer", [("127.0.0.1", 443), ("1.1.1.1", 443), (PUBLIC_IP, 8443), None])
def test_actual_peer_must_match_approved_destination(peer):
    stream = FakeStream(peer=peer)
    backend = PinnedNetworkBackend("hooks.example.com", 443, (PUBLIC_IP,), time.monotonic() + 5)
    with patch.object(httpcore.SyncBackend, "connect_tcp", return_value=stream):
        with pytest.raises(WebhookSecurityError):
            backend.connect_tcp("hooks.example.com", 443)
    assert stream.closed
    assert not stream.writes


def test_redirect_is_returned_without_following_private_location():
    stream = FakeStream(b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\nContent-Length: 0\r\n\r\n")
    with patch("backend.webhook_transport.resolve_addresses", return_value=(PUBLIC_IP,)), patch.object(
        httpcore.SyncBackend, "connect_tcp", return_value=stream,
    ) as connect:
        response = post_webhook(ENDPOINT, b"{}", {}, 5)
    assert response.status_code == 302
    assert connect.call_count == 1


def test_response_size_is_bounded():
    body = b"x" * (MAX_RESPONSE_BYTES + 1)
    stream = FakeStream(b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
    with patch("backend.webhook_transport.resolve_addresses", return_value=(PUBLIC_IP,)), patch.object(
        httpcore.SyncBackend, "connect_tcp", return_value=stream,
    ):
        with pytest.raises(WebhookSecurityError, match="ENDPOINT_RESPONSE_TOO_LARGE"):
            post_webhook(ENDPOINT, b"{}", {}, 5)
    assert stream.closed


def test_expired_deadline_and_changed_destination_cannot_connect():
    backend = PinnedNetworkBackend("hooks.example.com", 443, (PUBLIC_IP,), time.monotonic() - 1)
    with patch.object(httpcore.SyncBackend, "connect_tcp") as connect:
        with pytest.raises(httpcore.ConnectTimeout):
            backend.connect_tcp("hooks.example.com", 443)
        with pytest.raises(WebhookSecurityError, match="ENDPOINT_DESTINATION_CHANGED"):
            backend.connect_tcp("other.example.com", 443)
    connect.assert_not_called()


@pytest.mark.parametrize("checks", [[False], [True, False]])
def test_lost_lease_blocks_connection_or_request_write(checks):
    stream = FakeStream()
    with patch("backend.webhook_transport.resolve_addresses", return_value=(PUBLIC_IP,)), patch.object(
        httpcore.SyncBackend, "connect_tcp", return_value=stream,
    ):
        with pytest.raises(WebhookSecurityError, match="DELIVERY_LEASE_LOST"):
            post_webhook(ENDPOINT, b"{}", {}, 5, before_send=Mock(side_effect=checks))
    assert not stream.writes


def test_expired_deadline_blocks_request_after_tls():
    from backend.webhook_transport import _BoundedStream
    stream = FakeStream()
    bounded = _BoundedStream(stream, time.monotonic() - 1, None)
    with pytest.raises(httpcore.ReadTimeout):
        bounded.write(b"request")
    assert not stream.writes
