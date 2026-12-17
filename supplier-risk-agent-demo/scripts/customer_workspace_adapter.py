"""Adapt the existing read-only workspace probe to customer_evidence_runner."""
from __future__ import annotations

import json
import os
from pathlib import Path

from scripts.smoke_running_workspace import probe_running_workspace


def main() -> int:
    output = os.getenv("CUSTOMER_EVIDENCE_OUTPUT", "")
    tenant_id = os.getenv("CUSTOMER_EVIDENCE_TENANT_ID", "")
    target = os.getenv("CUSTOMER_EVIDENCE_TARGET", "")
    base_url = os.getenv("CUSTOMER_WORKSPACE_BASE_URL", "")
    if not output or not tenant_id or not base_url or target not in {"pilot", "production"}:
        print(json.dumps({"adapter": "blocked", "reason_code": "workspace_adapter_not_configured"}))
        return 2
    result = probe_running_workspace(
        base_url, token=os.getenv("RISK_PLATFORM_SMOKE_TOKEN", ""),
        expected_tenant_id=tenant_id, expected_auth_mode="oidc", target=target,
        timeout_seconds=8,
    )
    try:
        with Path(output).open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    except OSError:
        print(json.dumps({"adapter": "blocked", "reason_code": "workspace_adapter_output_unavailable"}))
        return 2
    return 0 if result.get("passed") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
