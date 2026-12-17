from __future__ import annotations

import json

import pytest

from scripts.customer_workspace_adapter import main


@pytest.mark.parametrize("passed", [True, False])
def test_workspace_adapter_uses_existing_probe_and_exit_status(tmp_path, monkeypatch, passed):
    output = tmp_path / "workspace.payload.json"
    values = {"CUSTOMER_EVIDENCE_OUTPUT": str(output), "CUSTOMER_EVIDENCE_TENANT_ID": "tenant-a", "CUSTOMER_EVIDENCE_TARGET": "production",
              "CUSTOMER_WORKSPACE_BASE_URL": "https://customer.example/api/v1", "RISK_PLATFORM_SMOKE_TOKEN": "restricted-value"}
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    def probe(url, **kwargs):
        assert url == values["CUSTOMER_WORKSPACE_BASE_URL"]
        assert kwargs == {"token": "restricted-value", "expected_tenant_id": "tenant-a", "expected_auth_mode": "oidc", "target": "production", "timeout_seconds": 8}
        return {"passed": passed, "schema_version": "running-workspace-smoke-v1"}
    monkeypatch.setattr("scripts.customer_workspace_adapter.probe_running_workspace", probe)
    assert main() == (0 if passed else 1)
    assert json.loads(output.read_text())["passed"] is passed
    original = output.read_bytes()
    assert main() == 2
    assert output.read_bytes() == original


@pytest.mark.parametrize("target", ["", "development"])
def test_unconfigured_adapter_does_not_probe(monkeypatch, capsys, target):
    monkeypatch.delenv("CUSTOMER_EVIDENCE_OUTPUT", raising=False)
    monkeypatch.setenv("CUSTOMER_EVIDENCE_TARGET", target)
    def forbidden(*args, **kwargs):
        raise AssertionError("not configured: no external probe")
    monkeypatch.setattr("scripts.customer_workspace_adapter.probe_running_workspace", forbidden)
    assert main() == 2
    assert "workspace_adapter_not_configured" in capsys.readouterr().out
