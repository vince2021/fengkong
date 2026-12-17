from __future__ import annotations

from datetime import datetime, timedelta, timezone
import copy
import base64
import hashlib
import json

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evidence_signing_trust import TRUST_DIRECTORY_SCHEMA_VERSION, directory_hash
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint

from scripts.evidence_envelope import canonical_json
from scripts.release_event_log import build_release_event_log, verify_release_event_log


def _events(now: datetime) -> list[dict[str, str]]:
    return [
        {
            "event_id": "evt-001",
            "event_type": "published",
            "occurred_at": (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
            "actor_ref": "ci-run-123",
            "actor_role": "release-bot",
            "change_ticket_ref": "chg-1001",
            "reason_code": "approved_release",
        },
        {
            "event_id": "evt-002",
            "event_type": "rollback_review_requested",
            "occurred_at": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
            "actor_ref": "operator-1",
            "actor_role": "release-operator",
            "change_ticket_ref": "chg-1001",
            "reason_code": "runtime_drift",
        },
    ]


def test_release_event_log_builds_and_verifies_chain():
    now = datetime.now(timezone.utc)
    payload = build_release_event_log(
        release_id="pilot-123",
        target="pilot",
        release_batch_id="run-123",
        events=_events(now),
        generated_at=now.isoformat().replace("+00:00", "Z"),
    )
    valid, failures = verify_release_event_log(
        payload,
        target="pilot",
        expected_release_id="pilot-123",
        expected_batch_id="run-123",
        now=now,
    )
    assert valid, failures
    assert payload["events"][0]["previous_hash"] == ""
    assert payload["events"][1]["previous_hash"] == payload["events"][0]["event_hash"]
    assert len(payload["log_hash"]) == 64


def test_release_event_log_tamper_and_target_mismatch_are_blocked():
    now = datetime.now(timezone.utc)
    payload = build_release_event_log(
        release_id="pilot-123",
        target="pilot",
        events=_events(now),
        generated_at=now.isoformat().replace("+00:00", "Z"),
    )
    tampered = copy.deepcopy(payload)
    tampered["events"][1]["reason_code"] = "changed"
    valid, failures = verify_release_event_log(tampered, target="pilot", expected_release_id="pilot-123", now=now)
    assert not valid
    assert any("event_hash" in failure or "log_hash" in failure for failure in failures)
    valid, failures = verify_release_event_log(payload, target="production", expected_release_id="pilot-123", now=now)
    assert not valid
    assert "target" in " ".join(failures)
    valid, failures = verify_release_event_log(payload, target="pilot", expected_batch_id="run-456", now=now)
    assert not valid
    assert "release_batch_id" in " ".join(failures)


def test_release_event_log_rejects_bad_sequence_and_stale_log():
    now = datetime.now(timezone.utc)
    with_bad_order = _events(now)
    with_bad_order[1]["occurred_at"] = (now - timedelta(minutes=3)).isoformat().replace("+00:00", "Z")
    try:
        build_release_event_log(
            release_id="pilot-123",
            target="pilot",
            events=with_bad_order,
            generated_at=now.isoformat().replace("+00:00", "Z"),
        )
    except ValueError as exc:
        assert "时间顺序" in str(exc)
    else:
        raise AssertionError("expected bad sequence to be rejected")
    stale = build_release_event_log(
        release_id="pilot-123",
        target="pilot",
        events=_events(now - timedelta(days=10)),
        generated_at=(now - timedelta(days=10)).isoformat().replace("+00:00", "Z"),
    )
    valid, failures = verify_release_event_log(stale, target="pilot", expected_release_id="pilot-123", now=now)
    assert not valid
    assert "过期" in " ".join(failures)


def _signed_log_and_directory(now: datetime, *, status: str = "active"):
    private = Ed25519PrivateKey.generate()
    private_bytes = private.private_bytes_raw()
    private_b64 = base64.b64encode(private_bytes).decode("ascii")
    public_key = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    entry = {
        "key_id": "release-key-v1",
        "algorithm": ED25519_SIGNATURE_ALGORITHM,
        "public_key": public_key,
        "public_key_fingerprint": public_key_fingerprint(public_key),
        "status": status,
        "not_before": "2026-01-01T00:00:00Z",
        "not_after": "2026-12-31T00:00:00Z",
    }
    if status == "revoked":
        entry["revocation_reference"] = "change-rotate-001"
    directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "customer-release-keys-2026q4",
        "issuer": "customer-kms",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [entry],
    }
    directory["directory_hash"] = directory_hash(directory)
    payload = build_release_event_log(
        release_id="pilot-123",
        target="pilot",
        release_batch_id="run-123",
        tenant_id="tenant-a",
        events=_events(now),
        generated_at=now.isoformat().replace("+00:00", "Z"),
        signing_private_key=private_b64,
        signing_key_id="release-key-v1",
        now=now,
    )
    return payload, directory


def test_signed_release_event_log_requires_trusted_key_and_tenant_boundary():
    now = datetime.now(timezone.utc)
    payload, directory = _signed_log_and_directory(now)
    valid, failures = verify_release_event_log(
        payload,
        target="pilot",
        expected_release_id="pilot-123",
        expected_batch_id="run-123",
        expected_tenant_id="tenant-a",
        trusted_directory=directory,
        now=now,
    )
    assert valid, failures
    assert payload["signature"]["algorithm"] == ED25519_SIGNATURE_ALGORITHM
    assert "private" not in json.dumps(payload).lower()

    valid, failures = verify_release_event_log(
        payload,
        target="pilot",
        expected_tenant_id="tenant-b",
        trusted_directory=directory,
        now=now,
    )
    assert not valid
    assert any("tenant_id" in failure for failure in failures)


def test_signed_release_event_log_rejects_tamper_missing_signature_and_revoked_key():
    now = datetime.now(timezone.utc)
    payload, directory = _signed_log_and_directory(now)
    tampered = copy.deepcopy(payload)
    tampered["signature"]["value"] = payload["signature"]["value"][:-2] + "aa"
    valid, failures = verify_release_event_log(tampered, trusted_directory=directory, now=now)
    assert not valid
    assert any("签名" in failure for failure in failures)

    unsigned = copy.deepcopy(payload)
    unsigned.pop("signature")
    valid, failures = verify_release_event_log(unsigned, trusted_directory=directory, now=now)
    assert not valid
    assert any("缺少" in failure for failure in failures)

    revoked_payload, revoked_directory = _signed_log_and_directory(now, status="revoked")
    valid, failures = verify_release_event_log(revoked_payload, trusted_directory=revoked_directory, now=now)
    assert not valid
    assert any("受信目录" in failure for failure in failures)


def test_event_lifecycle_requires_approval_before_execution_and_restore():
    now = datetime.now(timezone.utc)
    valid_events = [
        {"event_id": "evt-published", "event_type": "published", "occurred_at": (now - timedelta(minutes=5)).isoformat().replace("+00:00", "Z")},
        {"event_id": "evt-request", "event_type": "rollback_review_requested", "occurred_at": (now - timedelta(minutes=4)).isoformat().replace("+00:00", "Z")},
        {"event_id": "evt-approved", "event_type": "rollback_approved", "occurred_at": (now - timedelta(minutes=3)).isoformat().replace("+00:00", "Z")},
        {"event_id": "evt-executed", "event_type": "rollback_executed", "occurred_at": (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")},
        {"event_id": "evt-restored", "event_type": "restored", "occurred_at": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")},
    ]
    payload = build_release_event_log(
        release_id="pilot-lifecycle", target="production", events=valid_events,
        generated_at=now.isoformat().replace("+00:00", "Z"), now=now,
    )
    valid, failures = verify_release_event_log(payload, target="production", require_lifecycle=True, now=now)
    assert valid, failures

    invalid_events = [valid_events[0], valid_events[3]]
    invalid = build_release_event_log(
        release_id="pilot-lifecycle", target="production", events=invalid_events,
        generated_at=now.isoformat().replace("+00:00", "Z"), now=now,
    )
    valid, failures = verify_release_event_log(invalid, target="production", require_lifecycle=True, now=now)
    assert not valid
    assert any("lifecycle" in failure for failure in failures)


def test_model_governance_uncertain_commit_requires_status_and_audit_reconciliation():
    now = datetime.now(timezone.utc)
    events = [
        {"event_id": "evt-published", "event_type": "published", "occurred_at": (now - timedelta(minutes=4)).isoformat().replace("+00:00", "Z")},
        {"event_id": "evt-uncertain", "event_type": "model_governance_uncertain", "occurred_at": (now - timedelta(minutes=3)).isoformat().replace("+00:00", "Z"),
         "change_ticket_ref": "model-change-001", "reason_code": "model_governance_unavailable"},
        {"event_id": "evt-reconciled", "event_type": "model_governance_reconciled", "occurred_at": (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
         "change_ticket_ref": "model-change-001", "reason_code": "governance_committed_confirmed", "resolution_ref": "audit-001"},
    ]
    payload = build_release_event_log(
        release_id="pilot-governance-001", target="production", events=events,
        generated_at=now.isoformat().replace("+00:00", "Z"), now=now,
    )
    valid, failures = verify_release_event_log(payload, target="production", require_lifecycle=True, now=now)
    assert valid, failures

    unresolved = copy.deepcopy(payload)
    unresolved["events"].pop()
    unresolved["log_hash"] = hashlib.sha256(
        canonical_json({key: value for key, value in unresolved.items() if key != "log_hash"}).encode("utf-8")
    ).hexdigest()
    valid, failures = verify_release_event_log(unresolved, target="production", require_lifecycle=True, now=now)
    assert not valid
    assert any("不确定结果未核对" in failure for failure in failures)


def test_model_governance_events_reject_wrong_reason_or_orphan_resolution():
    now = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="model_governance_unavailable"):
        build_release_event_log(
            release_id="pilot-governance-002", target="pilot",
            events=[{"event_id": "evt-uncertain", "event_type": "model_governance_uncertain",
                     "occurred_at": now.isoformat().replace("+00:00", "Z"),
                     "change_ticket_ref": "model-change-002", "reason_code": "database_timeout"}],
            generated_at=now.isoformat().replace("+00:00", "Z"), now=now,
        )
    payload = build_release_event_log(
        release_id="pilot-governance-003", target="pilot",
        events=[{"event_id": "evt-reconciled", "event_type": "model_governance_reconciled",
                 "occurred_at": now.isoformat().replace("+00:00", "Z"),
                 "change_ticket_ref": "model-change-003", "reason_code": "governance_committed_confirmed",
                 "resolution_ref": "audit-003"}],
        generated_at=now.isoformat().replace("+00:00", "Z"), now=now,
    )
    # The builder accepts a structurally valid event; verification rejects
    # a resolution that has no preceding uncertain operation.
    valid, failures = verify_release_event_log(payload, target="pilot", now=now)
    assert not valid
    assert any("没有对应" in failure for failure in failures)
