"""HTTPS transport with validated DNS answers and pinned socket destinations."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import ipaddress
import socket
import ssl
import time
from urllib.parse import urlsplit

import httpcore
import httpx


MAX_RESPONSE_BYTES = 64 * 1024


class WebhookSecurityError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def public_address(value: str) -> str:
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise WebhookSecurityError("ENDPOINT_ADDRESS_INVALID") from exc
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise WebhookSecurityError("ENDPOINT_ADDRESS_BLOCKED")
    if isinstance(address, ipaddress.IPv6Address):
        if (address.scope_id or address.ipv4_mapped or address.sixtofour or address.teredo
                or address in ipaddress.ip_network("64:ff9b::/96")
                or address in ipaddress.ip_network("64:ff9b:1::/48")):
            raise WebhookSecurityError("ENDPOINT_ADDRESS_BLOCKED")
    return str(address)


def validate_endpoint(endpoint: str) -> httpx.URL:
    try:
        parsed = urlsplit(endpoint)
        if any(ord(char) < 32 or ord(char) == 127 for char in endpoint):
            raise ValueError("control character")
        if parsed.scheme != "https" or not parsed.hostname or "@" in parsed.netloc or parsed.fragment:
            raise ValueError("HTTPS endpoint required")
        port = parsed.port if parsed.port is not None else 443
        if not 1 <= port <= 65535:
            raise ValueError("invalid port")
        url = httpx.URL(endpoint)
    except (ValueError, httpx.InvalidURL) as exc:
        raise WebhookSecurityError("ENDPOINT_URL_INVALID") from exc
    hostname = url.raw_host.decode("ascii").lower().rstrip(".")
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith((".localhost", ".local", ".internal")):
        raise WebhookSecurityError("ENDPOINT_ADDRESS_BLOCKED")
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        public_address(hostname)
    return url


def resolve_addresses(hostname: str, port: int) -> tuple[str, ...]:
    answers = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    addresses = []
    for family, _, _, _, sockaddr in answers:
        if family not in {socket.AF_INET, socket.AF_INET6}:
            raise WebhookSecurityError("ENDPOINT_ADDRESS_INVALID")
        address = public_address(sockaddr[0])
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise WebhookSecurityError("ENDPOINT_DNS_EMPTY")
    return tuple(addresses)


class _BoundedStream(httpcore.NetworkStream):
    def __init__(self, stream, deadline: float, before_send: Callable[[], bool] | None) -> None:
        self.stream, self.deadline, self.before_send = stream, deadline, before_send

    def _timeout(self, timeout: float | None) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise httpcore.ReadTimeout("Webhook operation deadline exceeded")
        return min(timeout, remaining) if timeout is not None else remaining

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self.stream.read(max_bytes, timeout=self._timeout(timeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        if self.before_send and not self.before_send():
            raise WebhookSecurityError("DELIVERY_LEASE_LOST")
        self.stream.write(buffer, timeout=self._timeout(timeout))

    def close(self) -> None:
        self.stream.close()

    def start_tls(self, ssl_context, server_hostname: str | None = None, timeout: float | None = None):
        stream = self.stream.start_tls(ssl_context, server_hostname=server_hostname, timeout=self._timeout(timeout))
        return _BoundedStream(stream, self.deadline, self.before_send)

    def get_extra_info(self, info: str):
        return self.stream.get_extra_info(info)


class PinnedNetworkBackend(httpcore.SyncBackend):
    def __init__(self, hostname: str, port: int, addresses: tuple[str, ...], deadline: float,
                 before_send: Callable[[], bool] | None = None) -> None:
        self.hostname, self.port, self.addresses = hostname, port, addresses
        self.deadline, self.before_send = deadline, before_send
        self.connected_address: str | None = None

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if host != self.hostname or port != self.port:
            raise WebhookSecurityError("ENDPOINT_DESTINATION_CHANGED")
        last_error = None
        for address in self.addresses[:8]:
            if self.before_send and not self.before_send():
                raise WebhookSecurityError("DELIVERY_LEASE_LOST")
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise httpcore.ConnectTimeout("Webhook operation deadline exceeded")
            try:
                stream = super().connect_tcp(
                    address, port, timeout=min(timeout, remaining) if timeout is not None else remaining,
                    local_address=local_address, socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
                continue
            try:
                peer = stream.get_extra_info("server_addr")
                if not peer or public_address(peer[0]) != address or peer[1] != port:
                    raise WebhookSecurityError("ENDPOINT_PEER_MISMATCH")
            except Exception:
                stream.close()
                raise
            self.connected_address = address
            return _BoundedStream(stream, self.deadline, self.before_send)
        if last_error:
            raise last_error
        raise WebhookSecurityError("ENDPOINT_DNS_EMPTY")


@dataclass(frozen=True)
class WebhookResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes
    connected_address: str | None


def post_webhook(endpoint: str, body: bytes, headers: dict[str, str], timeout: float,
                 before_send: Callable[[], bool] | None = None) -> WebhookResponse:
    url = validate_endpoint(endpoint)
    deadline = time.monotonic() + timeout
    hostname, port = url.raw_host.decode("ascii"), url.port if url.port is not None else 443
    addresses = resolve_addresses(hostname, port)
    backend = PinnedNetworkBackend(hostname, port, addresses, deadline, before_send)
    # HTTPcore does not inherit environment proxies and retains the original TLS SNI/Host.
    with httpcore.ConnectionPool(
        ssl_context=ssl.create_default_context(), network_backend=backend, retries=0,
        max_connections=1, max_keepalive_connections=0,
    ) as pool:
        with pool.stream("POST", str(url), content=body, headers={**headers, "Accept-Encoding": "identity"},
                         extensions={"timeout": {key: timeout for key in ("connect", "read", "write", "pool")}}) as response:
            content = bytearray()
            for chunk in response.iter_stream():
                if len(content) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise WebhookSecurityError("ENDPOINT_RESPONSE_TOO_LARGE")
                content.extend(chunk)
            return WebhookResponse(response.status,
                                   {key.decode("ascii").lower(): value.decode("latin-1") for key, value in response.headers},
                                   bytes(content), backend.connected_address)
