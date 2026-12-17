from __future__ import annotations

import base64
from datetime import datetime, timezone
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evidence_signing_trust import (
    TRUST_DIRECTORY_SCHEMA_VERSION,
    directory_hash,
    load_trust_directory,
    validate_trust_directory,
    verify_trusted_evidence_key,
)
from backend.model_validation_signing import ED25519_SIGNATURE_ALGORITHM, public_key_fingerprint
from scripts.evidence_envelope import build_envelope
from scripts.pilot_readiness import build_report


AS_OF = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def _key(key_id: str, *, status: str = "active", not_after: str | None = "2026-12-31T00:00:00Z"):
    private = Ed25519PrivateKey.generate()
    private_bytes = private.private_bytes_raw()
    public_key = base64.b64encode(private.public_key().public_bytes_raw()).decode("ascii")
    entry = {
        "key_id": key_id,
        "algorithm": ED25519_SIGNATURE_ALGORITHM,
        "public_key": public_key,
        "public_key_fingerprint": public_key_fingerprint(public_key),
        "status": status,
        "not_before": "2026-01-01T00:00:00Z",
        "not_after": not_after,
    }
    if status == "revoked":
        entry["revocation_reference"] = f"revocation-{key_id}"
    return private_bytes, entry


def _directory(entry: dict) -> dict:
    directory = {
        "schema_version": TRUST_DIRECTORY_SCHEMA_VERSION,
        "directory_id": "customer-evidence-keys-2026q4",
        "issuer": "customer-kms",
        "published_at": "2026-10-01T00:00:00Z",
        "keys": [entry],
    }
    directory["directory_hash"] = directory_hash(directory)
    return directory


def _envelope(private_bytes: bytes, key_id: str):
    return build_envelope(
        {"passed": True},
        source="pytest",
        commit_sha="signed-commit",
        generated_at=AS_OF.isoformat().replace("+00:00", "Z"),
        signing_private_key=base64.b64encode(private_bytes).decode("ascii"),
        signing_key_id=key_id,
    )


@pytest.mark.parametrize("field, prefix", [
    ('"status":', '"status": "revoked", '),
    ('"keys":', r'"k\u0065ys": [], '),
])
def test_directory_rejects_duplicate_fields_even_when_hash_is_pinned(tmp_path, field, prefix):
    _, entry = _key("known")
    directory = _directory(entry)
    path = tmp_path / "trust.json"
    path.write_text(json.dumps(directory).replace(field, prefix + field))
    with pytest.raises(ValueError, match="受信签名目录无法读取"):
        load_trust_directory(path, directory["directory_hash"])


def test_trusted_directory_accepts_active_key_and_persists_safe_provenance(tmp_path):
    private, entry = _key("customer-kms-v2")
    directory = _directory(entry)
    evidence_dir = tmp_path / "evidence"
    evidence_dir.mkdir()
    (evidence_dir / "postgres-schema-report.json").write_text(json.dumps(_envelope(private, entry["key_id"])), encoding="utf-8")

    report = build_report(evidence_dir, now=AS_OF, trusted_directory=directory)
    item = report["checks"][0]
    assert item["status"] == "passed"
    assert item["provenance"]["signature"]["trusted"] is True
    assert item["provenance"]["signature"]["trust_directory_id"] == directory["directory_id"]
    assert '"public_key":' not in json.dumps(report, ensure_ascii=False)


def test_trusted_directory_rejects_unknown_revoked_and_expired_keys():
    private, entry = _key("known")
    directory = _directory(entry)
    unknown_private, unknown_entry = _key("unknown")
    unknown = verify_trusted_evidence_key(directory, _envelope(unknown_private, unknown_entry["key_id"])["signature"], as_of=AS_OF)
    assert unknown["verified"] is False
    assert unknown["reason"] == "unknown_key"

    revoked_private, revoked_entry = _key("revoked", status="revoked")
    revoked_directory = _directory(revoked_entry)
    revoked = verify_trusted_evidence_key(revoked_directory, _envelope(revoked_private, "revoked")["signature"], as_of=AS_OF)
    assert revoked["verified"] is False
    assert revoked["reason"] == "revoked"

    expired_private, expired_entry = _key("expired", not_after="2026-01-02T00:00:00Z")
    expired = verify_trusted_evidence_key(_directory(expired_entry), _envelope(expired_private, "expired")["signature"], as_of=AS_OF)
    assert expired["verified"] is False
    assert expired["reason"] == "expired"


@pytest.mark.parametrize("status", ["active", "retiring"])
@pytest.mark.parametrize("revoked_first", [True, False])
def test_revoked_public_key_cannot_be_trusted_under_an_alias(status, revoked_first):
    private, entry = _key("current", status=status)
    directory = _directory(entry)
    revoked = dict(entry, key_id="old", status="revoked", revocation_reference="receipt")
    directory["keys"].insert(0 if revoked_first else 1, revoked)
    directory["directory_hash"] = directory_hash(directory)
    signature = _envelope(private, "current")["signature"]
    with pytest.raises(ValueError, match="撤销状态冲突"):
        verify_trusted_evidence_key(directory, signature, as_of=AS_OF)


def test_distinct_replacement_key_remains_trusted_after_revocation():
    _, revoked = _key("old", status="revoked")
    private, replacement = _key("current")
    directory = _directory(revoked)
    directory["keys"].append(replacement)
    directory["directory_hash"] = directory_hash(directory)
    signature = _envelope(private, "current")["signature"]
    assert verify_trusted_evidence_key(directory, signature, as_of=AS_OF)["verified"]


def test_directory_rotation_allows_retiring_key_but_rejects_bad_hash(tmp_path):
    private, entry = _key("rotating", status="retiring")
    directory = _directory(entry)
    assert verify_trusted_evidence_key(directory, _envelope(private, entry["key_id"])["signature"], as_of=AS_OF)["verified"] is True
    path = tmp_path / "directory.json"
    path.write_text(json.dumps(directory), encoding="utf-8")
    assert load_trust_directory(path, expected_hash=directory["directory_hash"])["directory_id"] == directory["directory_id"]
    with pytest.raises(ValueError, match="锚点"):
        load_trust_directory(path, expected_hash="0" * 64)


def test_directory_schema_rejects_revocation_without_reference():
    _, entry = _key("revoked-no-reference", status="revoked")
    entry.pop("revocation_reference")
    directory = _directory(entry)
    with pytest.raises(ValueError, match="撤销回执"):
        validate_trust_directory(directory)
