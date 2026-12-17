from __future__ import annotations

import json
import io
import http.client
import pytest

from scripts.smoke_running_workspace import _MAX_RESPONSE_BYTES, probe_running_workspace


TENANT_ID = "tenant-demo-hengxin"


def _payload(path: str) -> object:
    payloads = {
        "/api/v1/health": {"status": "ok", "service": "supplier-risk-api", "api_version": "v1"},
        "/api/v1/auth/me": {"tenant_id": TENANT_ID, "client_id": "platform-console"},
        "/api/v1/health/workspace": {
            "schema_version": "workspace-runtime-diagnostic-v1",
            "status": "ready",
            "runtime": {"environment": "development", "auth_mode": "dev"},
            "scope": {"tenant_id": TENANT_ID, "client_id": "platform-console"},
            "database": {"state": "ready", "dialect": "sqlite", "at_head": True},
        },
        "/api/v1/counterparties": [{"id": "cp-1", "tenant_id": TENANT_ID}],
        "/api/v1/decisions/contract": {
            "contract_version": "2026-09-15",
            "tenant_id": TENANT_ID,
            "models": [{"key": "general"}],
            "pipelines": [{"code": "PIPELINE-GENERAL"}],
        },
    }
    return payloads[path]


def test_running_workspace_probe_is_get_only_and_redacts_token(monkeypatch):
    calls: list[tuple[str, str]] = []

    class Response:
        status = 200
        length = None

        def __init__(self, path: str):
            self.content = io.BytesIO(json.dumps(_payload(path)).encode())

        def read1(self, limit: int) -> bytes:
            return self.content.read(limit)

    class Connection:
        sock = None
        def __init__(self, host: str, port: int, **_kwargs):
            assert host == "127.0.0.1"
            assert port == 5196
            self.path = ""

        def request(self, method: str, path: str, headers: dict[str, str]):
            assert method == "GET"
            assert headers["Authorization"] == "Bearer sensitive-dev-token"
            self.path = path
            calls.append((method, path))

        def getresponse(self):
            return Response(self.path)

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPConnection", Connection)
    result = probe_running_workspace(
        "http://127.0.0.1:5196/api/v1",
        token="sensitive-dev-token",
        expected_tenant_id=TENANT_ID,
        expected_auth_mode="dev",
    )

    assert result["passed"] is True
    assert result["target"] == "development"
    assert result["transport"] == "local_http"
    assert result["counterparty_count"] == 1
    assert result["runtime"]["migration_at_head"] is True
    assert len(calls) == 5
    assert {method for method, _ in calls} == {"GET"}
    assert "sensitive-dev-token" not in json.dumps(result)
    assert "5196" not in json.dumps(result)


def test_running_workspace_probe_blocks_unsafe_target_before_network(monkeypatch):
    def fail(*_args, **_kwargs):
        raise AssertionError("unsafe target must not reach the network")

    monkeypatch.setattr("http.client.HTTPConnection", fail)
    result = probe_running_workspace(
        "http://risk.example.com/api/v1",
        token="token",
        expected_tenant_id=TENANT_ID,
    )
    assert result["passed"] is False
    assert result["endpoint_host"] == ""
    assert "HTTPS" in result["reason"]

    result = probe_running_workspace(
        "http://127.0.0.1:5196/api/v1?token=secret",
        token="token",
        expected_tenant_id=TENANT_ID,
    )
    assert result["passed"] is False


@pytest.mark.parametrize("host", ["127.0.0.2", "127.1", "2130706433", "0x7f000001", "0.0.0.0", "[::]", "[::1]", "[::ffff:127.0.0.1]", "internal.localhost"])
def test_customer_target_rejects_local_or_ambiguous_hosts_before_network(monkeypatch, host):
    def fail(*args, **kwargs):
        raise AssertionError("local customer target must not receive a token")
    monkeypatch.setattr("scripts.smoke_running_workspace._get_json", fail)
    result = probe_running_workspace(f"https://{host}/api/v1", token="sensitive-token", expected_tenant_id=TENANT_ID, target="pilot")
    assert result["passed"] is False
    assert result["checks"]["transport"] == "failed"
    assert "sensitive-token" not in json.dumps(result)


def test_running_workspace_probe_blocks_tenant_or_auth_mode_drift(monkeypatch):
    class Response:
        status = 200
        length = None

        def __init__(self, path: str):
            self.content = io.BytesIO(json.dumps(_payload(path)).encode())

        def read1(self, limit: int) -> bytes:
            return self.content.read(limit)

    class Connection:
        sock = None
        def __init__(self, *_args, **_kwargs):
            self.path = ""

        def request(self, _method: str, path: str, headers: dict[str, str]):
            self.path = path

        def getresponse(self):
            return Response(self.path)

        def close(self):
            pass

    monkeypatch.setattr("http.client.HTTPConnection", Connection)
    tenant_drift = probe_running_workspace(
        "http://localhost/api/v1",
        token="token",
        expected_tenant_id="tenant-other",
    )
    assert tenant_drift["passed"] is False
    assert tenant_drift["checks"]["auth"] == "failed"

    auth_drift = probe_running_workspace(
        "http://localhost/api/v1",
        token="token",
        expected_tenant_id=TENANT_ID,
        expected_auth_mode="oidc",
    )
    assert auth_drift["passed"] is False
    assert auth_drift["checks"]["runtime"] == "failed"


def test_customer_target_requires_https_oidc_postgres_and_matching_environment(monkeypatch):
    def get_json(_scheme, _host, _port, path, _token, _timeout):
        payload = json.loads(json.dumps(_payload(path)))
        if path.endswith("/health/workspace"):
            payload["runtime"] = {"environment": "production", "auth_mode": "oidc"}
            payload["database"] = {"state": "ready", "dialect": "postgresql", "at_head": True}
        return payload, None

    monkeypatch.setattr("scripts.smoke_running_workspace._get_json", get_json)
    passed = probe_running_workspace(
        "https://risk.customer.example/api/v1",
        token="sensitive-customer-token",
        expected_tenant_id=TENANT_ID,
        target="production",
    )
    assert passed["passed"] is True
    assert passed["target"] == "production"
    assert passed["transport"] == "https"
    assert passed["runtime"]["database_dialect"] == "postgresql"
    assert "sensitive-customer-token" not in json.dumps(passed)

    blocked = probe_running_workspace(
        "http://127.0.0.1:5196/api/v1",
        token="token",
        expected_tenant_id=TENANT_ID,
        target="pilot",
    )
    assert blocked["passed"] is False
    assert blocked["checks"]["transport"] == "failed"


@pytest.mark.parametrize("path,field,value,failed", [
    ("/api/v1/auth/me", None, [], "auth"),
    ("/api/v1/health/workspace", "scope", ["invalid"], "runtime"),
    ("/api/v1/health/workspace", "database", "invalid", "runtime"),
    ("/api/v1/health/workspace", "runtime", ["invalid"], "runtime"),
    ("/api/v1/decisions/contract", "models", "not-a-model-list", "decision_contract"),
    ("/api/v1/decisions/contract", "pipelines", ["not-a-pipeline"], "decision_contract"),
    ("/api/v1/decisions/contract", "models", [{"key": ""}], "decision_contract"),
    ("/api/v1/decisions/contract", "contract_version", None, "decision_contract"),
    ("/api/v1/counterparties", None, [{"tenant_id": TENANT_ID}], "counterparties"),
])
def test_workspace_rejects_malformed_response_shapes(monkeypatch, path, field, value, failed):
    def get_json(_scheme, _host, _port, request_path, _token, _timeout):
        payload = _payload(request_path)
        if request_path == path:
            if field is None:
                payload = value
            else:
                payload[field] = value
        return payload, None
    monkeypatch.setattr("scripts.smoke_running_workspace._get_json", get_json)
    result = probe_running_workspace("http://localhost/api/v1", token="secret-token", expected_tenant_id=TENANT_ID,
                                     expected_auth_mode="dev")
    assert result["passed"] is False
    assert result["checks"][failed] == "failed"
    assert "secret-token" not in json.dumps(result)


def test_workspace_rejects_oversized_valid_json_response(monkeypatch):
    class Response:
        status = 200
        length = None
        def read1(self, limit):
            return b' ' * limit
    class Connection:
        sock = None
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr("http.client.HTTPConnection", Connection)
    result = probe_running_workspace("http://localhost/api/v1", token="secret-token", expected_tenant_id=TENANT_ID)
    assert result["passed"] is False
    assert result["checks"]["health"] == "failed"
    assert "大小限制" in result["reason"]


def test_workspace_slow_response_body_exceeds_deadline(monkeypatch):
    ticks = iter([0.0, 0.1, 1.1])
    monkeypatch.setattr("scripts.smoke_running_workspace.time.monotonic", lambda: next(ticks))
    class Response:
        status = 200
        length = None
        def read1(self, limit): return b" "
    class Connection:
        sock = None
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr("http.client.HTTPConnection", Connection)
    result = probe_running_workspace("http://localhost/api/v1", token="private-token", expected_tenant_id=TENANT_ID, timeout_seconds=1)
    assert result["passed"] is False
    assert result["checks"]["health"] == "failed"
    assert "响应读取超时" in result["reason"]
    assert "private-token" not in json.dumps(result)


@pytest.mark.parametrize("declared_length,truncated", [(2, False), (12, True)])
def test_workspace_response_rejects_truncated_content_length(monkeypatch, declared_length, truncated):
    wire = f"HTTP/1.1 200 OK\r\nContent-Length: {declared_length}\r\n\r\n{{}}".encode()
    class FakeSocket:
        def makefile(self, mode): return io.BytesIO(wire)
    class Connection:
        sock = None
        def __init__(self, *args, **kwargs): pass
        def request(self, *args, **kwargs): pass
        def getresponse(self):
            response = http.client.HTTPResponse(FakeSocket())
            response.begin()
            return response
        def close(self): pass
    monkeypatch.setattr("http.client.HTTPConnection", Connection)
    from scripts.smoke_running_workspace import _get_json
    value, error = _get_json("http", "localhost", 80, "/api/v1/health", "private-token", 8)
    if truncated:
        assert value is None and error == "响应内容不完整"
    else:
        assert value == {} and error is None
