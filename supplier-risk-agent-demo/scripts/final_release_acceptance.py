"""Validate a detached customer acceptance of an already reconciled release.

This checks integrity and scope, not the signer's identity or artifact origin.
The caller must obtain the inputs from an independently controlled channel.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

from backend.evidence_signing_trust import load_trust_directory, verify_trusted_evidence_key
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint, verify_signature
from scripts.customer_pilot_acceptance import json_hash, verify_acceptance
from scripts.deployment_identity import delivery_deployment_identity
from scripts.evidence_envelope import ENVELOPE_VERSION, read_evidence_json
from scripts.pilot_release_gate import evaluate_report, verify_archive_manifest, verify_bundle_report
from scripts.release_evidence_age import DEFAULT_DELIVERY_MAX_AGE_HOURS, bounded_evidence_age, valid_delivery_max_age


def _time(value: Any) -> datetime | None:
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None
    return result if result.tzinfo is not None else None


def verify_final_signature(envelope: Any, *, acceptance: dict, tenant_id: str, batch_id: str,
                           commit_sha: str, directory: dict, now: datetime, max_age_hours: int = 168) -> list[str]:
    """Verify a customer-controlled envelope against an independently pinned directory."""
    if not isinstance(envelope, dict) or envelope.get("envelope_version") != ENVELOPE_VERSION:
        return ["后置签收签名封套版本无效"]
    failures: list[str] = []
    if envelope.get("payload") != acceptance or envelope.get("payload_hash") != json_hash(acceptance):
        failures.append("后置签收签名封套未绑定当前验收记录")
    provenance = envelope.get("provenance")
    if not isinstance(provenance, dict):
        return [*failures, "后置签收签名来源无效"]
    for field, expected in (("tenant_id", tenant_id), ("release_batch_id", batch_id), ("commit_sha", commit_sha)):
        if not isinstance(expected, str) or not expected or provenance.get(field) != expected:
            failures.append(f"后置签收签名来源 {field} 不一致")
    if not isinstance(provenance.get("source"), str) or not provenance["source"].strip():
        failures.append("后置签收签名来源缺失")
    generated = _time(provenance.get("generated_at"))
    accepted = _time(acceptance.get("accepted_at"))
    if generated is None or accepted is None or generated < accepted or generated > now + timedelta(minutes=5) or now - generated > timedelta(hours=max_age_hours):
        failures.append("后置签收签名时间无效或已过期")
    signature = envelope.get("signature")
    if not isinstance(signature, dict) or signature.get("algorithm") != ED25519_SIGNATURE_ALGORITHM:
        return [*failures, "后置签收缺少 Ed25519 签名"]
    body = {"envelope_version": envelope.get("envelope_version"), "provenance": provenance, "payload_hash": envelope.get("payload_hash")}
    public_key = signature.get("public_key")
    if signature.get("body") != body or signature.get("public_key_fingerprint") != public_key_fingerprint(public_key):
        failures.append("后置签收签名正文或公钥指纹不匹配")
    elif not verify_signature(ED25519_SIGNATURE_ALGORITHM, body, str(signature.get("value") or ""), public_key):
        failures.append("后置签收数字签名无效")
    else:
        try:
            trusted = verify_trusted_evidence_key(directory, signature, as_of=now)
            if not trusted.get("verified"):
                failures.append("后置签收密钥未通过受信目录")
        except (TypeError, ValueError):
            failures.append("后置签收受信目录无效")
    return failures


def final_acceptance_evidence_age(configured: int, *, readiness: dict, bundle: dict, reconciliation: dict) -> int:
    return bounded_evidence_age(configured, readiness.get("evidence_max_age_hours"),
                                bundle.get("evidence_max_age_hours"), reconciliation.get("evidence_max_age_hours"))


def verify_final_acceptance(*, readiness: dict, bundle: dict, archive: dict,
                            reconciliation: dict, acceptance: dict, tenant_id: str,
                            target: str, now: datetime | None = None,
                            expected_execution_id: str | None = None,
                            signature_envelope: dict | None = None,
                            trusted_directory: dict | None = None,
                            require_trusted_signature: bool = False,
                            max_age_hours: int = 168,
                            diagnostic_codes: set[str] | None = None) -> tuple[bool, list[str]]:
    current = now or datetime.now(timezone.utc)
    max_age_hours = final_acceptance_evidence_age(
        max_age_hours, readiness=readiness, bundle=bundle, reconciliation=reconciliation,
    )
    failures: list[str] = []
    if "evidence_max_age_hours" in reconciliation and not valid_delivery_max_age(reconciliation["evidence_max_age_hours"]):
        failures.append("对账报告证据有效期无效")
    require_current_production_intake = target == "production" and "customer_envelope_binding_version" in readiness
    _, readiness_failures = evaluate_report(
        readiness, target=target, now=current, max_age_hours=max_age_hours,
        require_intake_manifest=require_current_production_intake,
    )
    failures.extend(f"readiness: {failure}" for failure in readiness_failures)
    scope = dict(target=target, expected_tenant_id=tenant_id, expected_execution_id=expected_execution_id, now=current,
                 max_age_hours=max_age_hours)
    bundle_ok, bundle_failures = verify_bundle_report(bundle, readiness, diagnostic_codes=diagnostic_codes, **scope)
    archive_ok, archive_failures = verify_archive_manifest(archive, bundle, readiness, **scope)
    if not bundle_ok:
        failures.extend(f"bundle: {item}" for item in bundle_failures)
    if not archive_ok:
        failures.extend(f"archive: {item}" for item in archive_failures)
    batch = readiness.get("release_batch_id")
    release_id = archive.get("release_id")
    if not isinstance(batch, str) or not batch or not isinstance(release_id, str) or not release_id:
        failures.append("最终签收缺少发布批次或 release_id")
    if (reconciliation.get("reconciliation_version") != "release-evidence-reconciliation-v1"
            or reconciliation.get("reconciliation_hash") != json_hash({k: v for k, v in reconciliation.items() if k != "reconciliation_hash"})
            or reconciliation.get("status") != "passed" or reconciliation.get("failures") != []):
        failures.append("对账报告无效或未通过")
    for field, expected in (("target", target), ("tenant_id", tenant_id), ("release_batch_id", batch), ("release_id", release_id)):
        if reconciliation.get(field) != expected:
            failures.append(f"对账报告 {field} 与最终发布不一致")
    archive_execution_id = archive.get("execution_id")
    if reconciliation.get("execution_id") != archive_execution_id:
        failures.append("对账报告 execution_id 与发布归档不一致")
    reconciled = reconciliation.get("artifacts")
    for kind, payload in (("readiness", readiness), ("bundle-verification", bundle), ("archive", archive)):
        entry = reconciled.get(kind) if isinstance(reconciled, dict) else None
        if not isinstance(entry, dict) or entry.get("match") is not True or entry.get("hash") != json_hash(payload):
            failures.append(f"对账报告未绑定当前 {kind}")
    if "customer_envelope_binding_version" in readiness:
        entry = reconciled.get("intake-manifest") if isinstance(reconciled, dict) else None
        bundle_artifacts = bundle.get("artifacts")
        digest = bundle_artifacts.get("intake_manifest_hash") if isinstance(bundle_artifacts, dict) else None
        if (not isinstance(entry, dict) or entry.get("match") is not True or not isinstance(digest, str)
                or entry.get("expected_hash") != digest or entry.get("bundle_hash") != digest):
            failures.append("对账报告未绑定当前 intake-manifest")
            if diagnostic_codes is not None:
                diagnostic_codes.add("signoff_intake_not_reconciled")
    expected_hashes = {"readiness": json_hash(readiness), "bundle-verification": json_hash(bundle),
                       "release-archive": json_hash(archive), "reconciliation": json_hash(reconciliation)}
    identity, _ = delivery_deployment_identity(readiness, bundle, archive, required=target == "production")
    valid, acceptance_failures = verify_acceptance(
        acceptance, target=target, tenant_id=tenant_id, release_batch_id=batch, release_id=release_id,
        expected_artifact_hashes=expected_hashes, expected_deployment_identity=identity,
        require_accepted=True, reject_unexpected_artifacts=True, now=current, max_age_hours=max_age_hours,
    )
    if not valid:
        failures.extend(f"final-acceptance: {item}" for item in acceptance_failures)
    accepted_at = _time(acceptance.get("accepted_at"))
    archive_at = _time(archive.get("generated_at"))
    reconciliation_at = _time(reconciliation.get("generated_at"))
    for label, generated_at in (("就绪报告", _time(readiness.get("generated_at"))), ("对账报告", reconciliation_at)):
        if generated_at is None:
            failures.append(f"{label}生成时间无效")
        elif generated_at > current + timedelta(minutes=5):
            failures.append(f"{label}生成时间来自未来")
        elif current - generated_at > timedelta(hours=max_age_hours):
            failures.append(f"{label}已过期")
    readiness_at = _time(readiness.get("generated_at"))
    bundle_at = _time(bundle.get("generated_at"))
    if readiness_at is not None and bundle_at is not None and bundle_at < readiness_at:
        failures.append("发布包生成时间早于就绪报告")
    if bundle_at is not None and archive_at is not None and archive_at < bundle_at:
        failures.append("归档生成时间早于发布包")
    if archive_at is not None and reconciliation_at is not None and reconciliation_at < archive_at:
        failures.append("对账报告生成时间早于发布归档")
    for label, created in (("archive", archive_at), ("reconciliation", reconciliation_at)):
        if created is None or accepted_at is None or accepted_at < created:
            failures.append(f"最终签收时间早于 {label} 或时间无效")
    if (require_trusted_signature or trusted_directory is not None) and (signature_envelope is None or trusted_directory is None):
        failures.append("后置签收缺少签名封套或受信目录")
    elif signature_envelope is not None:
        if trusted_directory is None:
            failures.append("后置签收签名缺少受信目录")
        else:
            failures.extend(verify_final_signature(signature_envelope, acceptance=acceptance, tenant_id=tenant_id,
                                                  batch_id=batch, commit_sha=readiness.get("expected_commit_sha"),
                                                  directory=trusted_directory, now=current, max_age_hours=max_age_hours))
    return not failures, failures


def _load(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError("artifact 不存在或不能是符号链接")
    value = read_evidence_json(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("artifact 必须为 JSON 对象")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="校验独立后置签收，不执行发布或证明签收人身份")
    parser.add_argument("--target", choices=("pilot", "production"), required=True)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--execution-id", help="独立核验的客户执行编号")
    parser.add_argument("--max-age-hours", type=int, default=DEFAULT_DELIVERY_MAX_AGE_HOURS, help="证据有效期（1–168 小时）")
    for name in ("readiness", "bundle", "archive", "reconciliation", "acceptance"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--signature-envelope", type=Path)
    parser.add_argument("--trust-directory", type=Path)
    parser.add_argument("--expected-trust-directory-hash")
    parser.add_argument("--require-trusted-signature", action="store_true")
    args = parser.parse_args()
    try:
        if not valid_delivery_max_age(args.max_age_hours):
            raise ValueError("delivery_max_age_invalid")
        if args.signature_envelope or args.trust_directory or args.expected_trust_directory_hash or args.require_trusted_signature:
            if not args.signature_envelope or not args.trust_directory or not args.expected_trust_directory_hash:
                raise ValueError("missing independent trust anchor")
            directory = load_trust_directory(args.trust_directory, args.expected_trust_directory_hash)
            envelope = _load(args.signature_envelope)
        else:
            directory = envelope = None
        artifacts = {name: _load(getattr(args, name)) for name in ("readiness", "bundle", "archive", "reconciliation", "acceptance")}
        applied_hours = final_acceptance_evidence_age(
            args.max_age_hours, readiness=artifacts["readiness"],
            bundle=artifacts["bundle"], reconciliation=artifacts["reconciliation"],
        )
        passed, failures = verify_final_acceptance(
            **artifacts,
            target=args.target, tenant_id=args.tenant_id, expected_execution_id=args.execution_id,
            signature_envelope=envelope, trusted_directory=directory,
            require_trusted_signature=args.require_trusted_signature, max_age_hours=applied_hours,
        )
        print(json.dumps({"final_acceptance": "passed" if passed else "blocked", "failures": failures,
                          "evidence_max_age_hours": applied_hours,
                          "identity_verified": False, "release_authorized": False}, ensure_ascii=False))
        return 0 if passed else 1
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        print(json.dumps({"final_acceptance": "invalid", "release_authorized": False}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise System.exit(main())
