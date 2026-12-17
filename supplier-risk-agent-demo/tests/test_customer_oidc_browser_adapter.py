"""Adapter contract tests. The real browser is an explicit opt-in rehearsal."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from scripts.validate_customer_evidence import validate_customer_payload

ROOT = Path(__file__).resolve().parents[1]


def test_node_oidc_adapter_contract():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the browser adapter contract")
    result = subprocess.run([node, "--test", "tests/customer_oidc_browser_adapter.test.cjs"],
                            cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_rehearsal_schema_cannot_be_intaken_as_customer_oidc():
    payload = {"schema_version": "oidc-browser-rehearsal-v1", "evidence_scope": "local-synthetic-rehearsal",
               "passed": True, "environment": "local-synthetic", "test_run_id": "local-run",
               "tenant_id": "tenant-demo-hengxin", "checks": {key: "passed" for key in
               ("login", "pkce_callback", "token_refresh", "logout", "role_matrix", "tenant_isolation")}}
    assert validate_customer_payload("oidc", payload, expected_tenant_id="tenant-demo-hengxin", expected_target="pilot")


@pytest.mark.skipif(os.getenv("RUN_OIDC_BROWSER_TESTS") != "1", reason="Explicit opt-in browser rehearsal only")
@pytest.mark.parametrize("scenario,check", [("success", None), ("postgres-success", None), ("deny-refresh", "token_refresh"),
    ("deny-logout", "logout"), ("wrong-tenant", "login"), ("wrong-password", "login"), ("invalid-api", "login"),
    ("api-redirect", "login")])
def test_real_browser_rehearsal(tmp_path, scenario, check):
    from scripts.oidc_browser_rehearsal import rehearse

    postgres_bin = os.getenv("OIDC_TEST_POSTGRES_BIN")
    if scenario == "postgres-success" and not postgres_bin:
        pytest.skip("OIDC_TEST_POSTGRES_BIN is required for the isolated PostgreSQL variant")
    summary = rehearse(tmp_path / "result", os.getenv("OIDC_TEST_NODE", "node"),
                       os.getenv("OIDC_TEST_BROWSER_EXECUTABLE"),
                       "success" if scenario == "postgres-success" else scenario,
                       postgres_bin_dir=Path(postgres_bin) if scenario == "postgres-success" else None)
    assert summary["database"] == (
        {"dialect": "postgresql", "at_head": True, "server_identity_verified": True, "cluster_stopped": True}
        if scenario == "postgres-success" else {"dialect": "sqlite"}
    )
    raw_path = tmp_path / "result/oidc-browser-rehearsal.json"
    payload = json.loads(raw_path.read_bytes())
    assert summary["release_authorized"] is False
    assert payload["schema_version"] == "oidc-browser-rehearsal-v1"
    assert bool(payload["passed"]) is (check is None)
    assert summary["adapter_exit_code"] == (0 if check is None else 1)
    assert validate_customer_payload("oidc", payload, expected_tenant_id="tenant-demo-hengxin", expected_target="pilot")
    if check:
        assert payload["checks"][check] == "failed"
        assert payload["reason_code"] == "oidc_browser_" + check + "_failed"
        assert summary["observed"]["logouts"] == 0
        if check == "login":
            assert all(payload["checks"][key] == "not_run" for key in ("token_refresh", "role_matrix", "tenant_isolation", "logout"))
            assert summary["observed"]["pkce_exchanges"] == (1 if scenario in ("wrong-tenant", "api-redirect") else 0)
            if scenario == "invalid-api":
                assert payload["login_ui_state"] == "api_configuration_error"
                assert summary["observed"]["authorizations"] == 0
            if scenario == "api-redirect":
                assert summary["redirect_observed"]["responses"] >= 1
                assert summary["redirect_observed"]["target_requests"] == 0
        elif check == "token_refresh":
            assert summary["observed"]["logins"] == summary["observed"]["pkce_exchanges"] == 1
            assert summary["observed"]["refreshes"] == 0
            assert all(payload["checks"][key] == "not_run" for key in ("role_matrix", "tenant_isolation", "logout"))
        else:
            assert all(payload["checks"][key] == "passed" for key in ("token_refresh", "role_matrix", "tenant_isolation"))
            assert summary["observed"]["logout_denials"] == 1
            assert payload["logout_failure_step"] == "provider_response"
            if "logout_ui_state" in payload:
                assert payload["logout_ui_state"] in {"logout_present", "signed_out", "auth_error", "other", "unavailable"}
    else:
        assert all(value == "passed" for value in payload["checks"].values())
        assert summary["observed"]["logins"] == 3
        assert summary["observed"]["pkce_exchanges"] == 3
        assert summary["observed"]["refreshes"] >= 1
        assert summary["observed"]["logouts"] == 1
        raw_hash = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        assert summary["intake_boundary"] == {
            "passed": True, "targets": {"pilot": True, "production": True}, "input_sha256": raw_hash,
        }
        for target in ("pilot", "production"):
            output = tmp_path / "result" / f"intake-{target}"
            manifest = json.loads((output / "intake-manifest.json").read_bytes())
            oidc = next(entry for entry in manifest["entries"] if entry["kind"] == "oidc")
            assert manifest["strict"] is True and manifest["target"] == target
            assert manifest["execution_id"] == payload["test_run_id"]
            assert "oidc" in manifest["required_invalid"]
            assert oidc["input_hash"] == raw_hash
            assert {path.name for path in output.iterdir()} == {"intake-manifest.json"}
