"""Shared, non-secret deployment version binding for delivery artifacts."""
from __future__ import annotations

from typing import Any

from scripts.customer_execution_receipt import DEPLOYMENT_IDENTITY_KEYS, normalize_deployment_identity


def report_deployment_identity(
    report: Any, label: str, *, required: bool = True,
) -> tuple[dict[str, str] | None, list[str]]:
    checks = report.get("checks") if isinstance(report, dict) else None
    if isinstance(checks, dict):
        item = checks.get("deployment_identity")
    elif isinstance(checks, list):
        item = next((value for value in checks if isinstance(value, dict) and value.get("key") == "deployment_identity"), None)
    else:
        item = None
    if not isinstance(item, dict) or item.get("status") != "passed":
        return None, [f"{label} 缺少通过的 deployment identity check"] if required else []
    observed = item.get("observed")
    if not isinstance(observed, dict):
        return None, [f"{label} deployment identity 缺少 observed identity"]
    return normalize_deployment_identity(
        {key: observed.get(key) for key in DEPLOYMENT_IDENTITY_KEYS},
        label=f"{label} deployment identity",
    )


def bind_deployment_identities(
    sources: list[tuple[str, Any]], *, required: bool,
) -> tuple[dict[str, str] | None, list[str]]:
    """Validate every declared projection and compare even when hashes were recomputed."""
    identity = None
    source_label = None
    failures: list[str] = []
    for label, value in sources:
        if value is None:
            if required:
                failures.append(f"{label} deployment_identity 缺失")
            continue
        normalized, errors = normalize_deployment_identity(value, label=f"{label} deployment_identity")
        failures.extend(errors)
        if normalized is not None:
            if identity is None:
                identity, source_label = normalized, label
            elif normalized != identity:
                failures.append(f"{label} deployment_identity 与 {source_label} 不一致")
    return identity, failures


def delivery_deployment_identity(
    readiness: Any, bundle: Any, archive: Any, *, required: bool,
) -> tuple[dict[str, str] | None, list[str]]:
    readiness_identity, readiness_failures = report_deployment_identity(readiness, "readiness", required=required)
    bundle_artifacts = bundle.get("artifacts") if isinstance(bundle, dict) else None
    identity, binding_failures = bind_deployment_identities(
        [
            ("readiness", readiness_identity),
            ("release bundle", bundle_artifacts.get("deployment_identity") if isinstance(bundle_artifacts, dict) else None),
            ("release archive", archive.get("deployment_identity") if isinstance(archive, dict) else None),
        ],
        required=required,
    )
    return identity, readiness_failures + binding_failures


def artifact_deployment_identity(
    value: dict[str, Any], kind: str, *, required: bool,
) -> tuple[dict[str, str] | None, list[str]]:
    if kind in {"readiness", "preflight"}:
        return report_deployment_identity(value, kind, required=required)
    if kind == "bundle-verification":
        artifacts = value.get("artifacts")
        identity = artifacts.get("deployment_identity") if isinstance(artifacts, dict) else None
    elif kind == "runtime-identity":
        payload = value.get("payload") if value.get("envelope_version") == "evidence-envelope-v1" else value
        identity = {key: payload.get(key) for key in DEPLOYMENT_IDENTITY_KEYS} if isinstance(payload, dict) else None
        if isinstance(identity, dict) and all(item is None for item in identity.values()):
            identity = None
    elif kind in {"customer-execution-receipt", "customer-execution-chain", "review-receipt", "release-archive", "archive", "customer-acceptance"}:
        identity = value.get("deployment_identity")
    else:
        return None, []
    return bind_deployment_identities([(kind, identity)], required=required)
