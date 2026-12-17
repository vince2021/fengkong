from __future__ import annotations

import json
import http.client
import io

import pytest

from scripts.pilot_readiness import _status_for
from scripts.runtime_identity_evidence import observe_runtime_identity


EXPECTED = {
    "image_digest": "sha256:" + "a" * 64,
    "commit_sha": "commit-1",
    "migration_head": "head-1",
}


def test_runtime_observation_captures_safe_ready_payload(monkeypatch):
    class Response:
        status = 200

        def read(self, _limit):
            return json.dumps(
                {
                    "schema_version": "deployment-runtime-identity-v1",
                    "status": "ready",
                    **EXPECTED,
                    "checks": {
                        "image_digest": {"status": "ready"},
                        "commit_sha": {"status": "ready"},
                        "migration_head": {"status": "ready"},
                    },
                }
            ).encode()

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, headers):
            assert method == "GET"
            assert path == "/api/v1/health/deployment-identity"
            assert headers["Accept"] == "application/json"

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    payload = observe_runtime_identity(
        "https://runtime.example.com/api/v1/health/deployment-identity?token=secret",
        expected=EXPECTED,
    )
    assert payload["passed"] is False
    assert payload["checks"]["https_endpoint"] == "failed"

    payload = observe_runtime_identity(
        "https://runtime.example.com/api/v1/health/deployment-identity",
        expected=EXPECTED,
        release_batch_id="run-123",
    )
    assert payload["passed"] is True
    assert payload["endpoint_host"] == "runtime.example.com"
    assert payload["release_batch_id"] == "run-123"
    assert "token" not in json.dumps(payload)
    status, reason, passed = _status_for(
        type("Spec", (), {"key": "runtime_identity_observation"})(), payload
    )
    assert (status, reason, passed) == ("passed", None, True)


def test_runtime_observation_blocks_identity_drift(monkeypatch):
    class Response:
        status = 200

        def read(self, _limit):
            return json.dumps(
                {
                    "schema_version": "deployment-runtime-identity-v1",
                    "status": "ready",
                    "image_digest": "sha256:" + "b" * 64,
                    "commit_sha": "commit-1",
                    "migration_head": "head-1",
                    "checks": {
                        "image_digest": {"status": "ready"},
                        "commit_sha": {"status": "ready"},
                        "migration_head": {"status": "ready"},
                    },
                }
            ).encode()

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, path, headers):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    payload = observe_runtime_identity("https://runtime.example.com/identity", expected=EXPECTED)
    assert payload["passed"] is False
    assert payload["checks"]["expected_identity"] == "failed"
    status, reason, passed = _status_for(
        type("Spec", (), {"key": "runtime_identity_observation"})(), payload
    )
    assert status == "failed"
    assert passed is False


def test_runtime_observation_blocks_tenant_drift(monkeypatch):
    class Response:
        status = 200

        def read(self, _limit):
            return json.dumps({
                "schema_version": "deployment-runtime-identity-v1",
                "status": "ready",
                **EXPECTED,
                "tenant_id": "tenant-a",
                "checks": {
                    "image_digest": {"status": "ready"},
                    "commit_sha": {"status": "ready"},
                    "migration_head": {"status": "ready"},
                },
            }).encode()

    class Connection:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPSConnection", Connection)
    payload = observe_runtime_identity("https://runtime.example.com/identity", expected=EXPECTED, expected_tenant_id="tenant-b")
    assert payload["passed"] is False
    assert payload["checks"]["expected_identity"] == "failed"


def test_runtime_observation_rejects_non_https_without_network():
    payload = observe_runtime_identity("http://runtime.example.com/identity", expected=EXPECTED)
    assert payload["passed"] is False
    assert payload["endpoint_host"] is None


@pytest.mark.parametrize("kind", ["complete", "truncated", "over_limit"])
def test_runtime_observation_requires_complete_bounded_response(monkeypatch, kind):
    body = json.dumps({
        "schema_version": "deployment-runtime-identity-v1", "status": "ready", **EXPECTED,
        "checks": {key: {"status": "ready"} for key in EXPECTED},
        "secret": "private-response-marker",
    }).encode()
    if kind == "over_limit":
        body += b" " * (65537 - len(body))
    declared = len(body) + (10 if kind == "truncated" else 0)
    wire = f"HTTP/1.1 200 OK\r\nContent-Length: {declared}\r\n\r\n".encode() + body

    class Socket:
        def makefile(self, mode): return io.BytesIO(wire)

    class Connection:
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self):
            response = http.client.HTTPResponse(Socket())
            response.begin()
            return response
        def close(self): pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    result = observe_runtime_identity("https://runtime.example.com/identity", expected=EXPECTED)
    assert result["passed"] is (kind == "complete")
    assert "private-response-marker" not in json.dumps(result)


@pytest.mark.parametrize("authority,expected_host", [
    ("runtime.example:8443", "runtime.example:8443"),
    ("[2001:db8::12]:8443", "[2001:db8::12]:8443"),
    ("[2001:db8::12]", "[2001:db8::12]"),
])
@pytest.mark.parametrize("probe", ["runtime", "workspace"])
def test_probe_serializes_host_header(monkeypatch, authority, expected_host, probe):
    from scripts.smoke_running_workspace import _get_json
    from urllib.parse import urlparse

    sent = []
    class Socket:
        def sendall(self, data): sent.append(data)
        def settimeout(self, value): pass
        def close(self): pass
    class Response:
        status = 200
        length = 0
        def read(self, limit): return b'{}'
        def read1(self, limit):
            if getattr(self, "done", False): return b""
            self.done = True
            return b'{}'
    base_connection = http.client.HTTPConnection
    class Connection(base_connection):
        default_port = 443
        def __init__(self, host, port, *, timeout, context):
            super().__init__(host, port, timeout=timeout)
            self.sock = Socket()
        def getresponse(self): return Response()
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    url = f"https://{authority}/identity"
    if probe == "runtime":
        observe_runtime_identity(url, expected=EXPECTED)
    else:
        parsed = urlparse(url)
        value, error = _get_json("https", parsed.hostname, parsed.port or 443, parsed.path, "private-token", 8)
        assert (value, error) == ({}, None)
    headers = b"".join(sent).decode("ascii").split("\r\n")
    assert [line for line in headers if line.lower().startswith("host:")] == [f"Host: {expected_host}"]
