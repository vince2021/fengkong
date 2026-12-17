"""Recheck the original PostgreSQL envelope behind a readiness projection."""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path

from scripts.evidence_envelope import canonical_json
from scripts.postgres_business_evidence import scenario_coverage

POSTGRES_EVIDENCE_FILE = "postgres-business-regression.json"
POSTGRES_ARCHIVE_KIND = "postgres-business"


def verify_postgres_binding(report: object, evidence_dir: Path, *, now: datetime,
                            trusted_directory: dict | None = None, max_age_hours: int = 168,
                            postgres_evidence_path: Path | None = None) -> tuple[str | None, str | None]:
    """Return the canonical envelope hash or an opaque failure, never paths/logs.

    Local imports keep the raw execution validator free of release imports.
    The snapshot's independently anchored index additionally binds exact bytes.
    """
    from scripts.pilot_readiness import EVIDENCE_SPECS, _load_envelope, _status_for

    path = postgres_evidence_path if postgres_evidence_path is not None else evidence_dir / POSTGRES_EVIDENCE_FILE
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return None, "postgres_binding_file_missing_or_unsafe"
    if not isinstance(report, dict) or not isinstance(report.get("checks"), list):
        return None, "postgres_binding_readiness_invalid"
    rows = [item for item in report["checks"] if isinstance(item, dict) and item.get("key") == "postgres_business"]
    if len(rows) != 1:
        return None, "postgres_binding_readiness_invalid"
    try:
        with path.open("rb") as source:
            before = source.read(2 * 1024 * 1024 + 1)
        if len(before) > 2 * 1024 * 1024:
            return None, "postgres_binding_file_invalid"
        payload, provenance, error = _load_envelope(
            path, now=now, max_age=timedelta(hours=max_age_hours), trusted_directory=trusted_directory,
            expected_tenant_id=report.get("tenant_id"), expected_release_batch_id=report.get("release_batch_id"), encoded=before)
        if error:
            return None, "postgres_binding_envelope_invalid"
        spec = next(item for item in EVIDENCE_SPECS if item.key == "postgres_business")
        status, reason, _ = _status_for(spec, payload, now=now, max_age=timedelta(hours=max_age_hours), provenance=provenance)
        if status != "passed":
            return None, reason or "postgres_binding_execution_invalid"
        if report.get("expected_commit_sha") is not None and provenance.get("commit_sha") != report["expected_commit_sha"]:
            return None, "postgres_binding_commit_mismatch"
        expected = {**{key: payload[key] for key in ("suite", "runner", "database_dialect", "summary", "execution_context")},
                    "scenario_coverage": scenario_coverage(payload)}
        if rows[0].get("status") != "passed" or rows[0].get("observed") != expected:
            return None, "postgres_binding_observed_mismatch"
        if rows[0].get("provenance") != provenance:
            return None, "postgres_binding_provenance_mismatch"
        with path.open("rb") as source:
            after = source.read(2 * 1024 * 1024 + 1)
        if path.is_symlink() or before != after:
            return None, "postgres_binding_file_changed"
        envelope = json.loads(before)
        return hashlib.sha256(canonical_json(envelope).encode()).hexdigest(), None
    except (OSError, UnicodeError, ValueError, TypeError, KeyError):
        return None, "postgres_binding_file_invalid"
