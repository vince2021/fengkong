from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

import pytest

from scripts.customer_pilot_release import assemble_release, main
from scripts.release_event_log import build_release_event_log
from test_verify_release_bundle import _bundle_inputs


NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def _inputs(tmp_path):
    evidence_dir, _, readiness_path, preflight_path, manifest_path = _bundle_inputs(tmp_path)
    return evidence_dir, readiness_path, preflight_path, manifest_path


def test_assembly_builds_pilot_bundle_and_archive(tmp_path):
    evidence_dir, readiness_path, preflight_path, manifest_path = _inputs(tmp_path)
    bundle_path = tmp_path / "release" / "bundle.json"
    archive_path = tmp_path / "release" / "archive.json"

    result = assemble_release(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        bundle_output_path=bundle_path,
        archive_output_path=archive_path,
        release_id="pilot-20261005-001",
        archive_artifacts={"preflight": preflight_path},
        now=NOW,
    )

    assert result["status"] == "passed"
    assert result["bundle_status"] == "passed"
    assert result["archive_status"] == "ready"
    assert bundle_path.is_file()
    assert archive_path.is_file()
    archive = json.loads(archive_path.read_text(encoding="utf-8"))
    assert archive["status"] == "ready"
    assert archive["release_id"] == "pilot-20261005-001"


def test_assembly_binds_event_log_into_bundle_and_archive(tmp_path):
    evidence_dir, readiness_path, preflight_path, manifest_path = _inputs(tmp_path)
    event_path = tmp_path / "release-events.json"
    event_payload = build_release_event_log(
        release_id="pilot-20261005-001",
        target="pilot",
        events=[{
            "event_id": "evt-001",
            "event_type": "published",
            "occurred_at": (NOW - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
            "actor_role": "release-bot",
            "change_ticket_ref": "chg-1001",
            "reason_code": "approved_release",
        }],
        generated_at=NOW.isoformat().replace("+00:00", "Z"),
        now=NOW,
    )
    event_path.write_text(json.dumps(event_payload), encoding="utf-8")
    bundle_path = tmp_path / "event-bundle.json"
    archive_path = tmp_path / "event-archive.json"
    result = assemble_release(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        bundle_output_path=bundle_path,
        archive_output_path=archive_path,
        release_id="pilot-20261005-001",
        release_event_log_path=event_path,
        now=NOW,
    )
    assert result["status"] == "passed"
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    archive = json.loads(archive_path.read_text(encoding="utf-8"))
    assert bundle["artifacts"]["release_event_log_hash"]
    assert any(item["kind"] == "release-event-log" for item in archive["artifacts"])


def test_blocked_bundle_never_generates_successful_archive(tmp_path):
    evidence_dir, readiness_path, preflight_path, manifest_path = _inputs(tmp_path)
    preflight = json.loads(preflight_path.read_text(encoding="utf-8"))
    preflight["status"] = "blocked"
    preflight_path.write_text(json.dumps(preflight), encoding="utf-8")
    bundle_path = tmp_path / "bundle.json"
    archive_path = tmp_path / "archive.json"

    result = assemble_release(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        bundle_output_path=bundle_path,
        archive_output_path=archive_path,
        release_id="pilot-20261005-002",
        require_archive=True,
        now=NOW,
    )

    assert result["status"] == "blocked"
    assert result["bundle_status"] == "blocked"
    assert result["archive_status"] == "blocked"
    assert bundle_path.is_file()
    assert not archive_path.exists()
    assert not any("archive_hash" in failure for failure in result["failures"])


def test_require_archive_without_release_identity_is_blocked(tmp_path):
    evidence_dir, readiness_path, preflight_path, manifest_path = _inputs(tmp_path)
    result = assemble_release(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        bundle_output_path=tmp_path / "bundle.json",
        require_archive=True,
        now=NOW,
    )

    assert result["status"] == "blocked"
    assert result["archive_status"] == "blocked"
    assert any("release_id" in failure for failure in result["failures"])


def test_assembly_refuses_to_overwrite_bundle_or_archive(tmp_path):
    evidence_dir, readiness_path, preflight_path, manifest_path = _inputs(tmp_path)
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text('{"sentinel":"bundle"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="拒绝覆盖"):
        assemble_release(
            target="pilot",
            readiness_report_path=readiness_path,
            preflight_report_path=preflight_path,
            evidence_dir=evidence_dir,
            intake_manifest_path=manifest_path,
            bundle_output_path=bundle_path,
            now=NOW,
        )
    assert bundle_path.read_text(encoding="utf-8") == '{"sentinel":"bundle"}\n'

    first_bundle = tmp_path / "first-bundle.json"
    archive_path = tmp_path / "archive.json"
    first = assemble_release(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        bundle_output_path=first_bundle,
        archive_output_path=archive_path,
        release_id="pilot-20261005-003",
        now=NOW,
    )
    assert first["status"] == "passed"
    archive_before = archive_path.read_text(encoding="utf-8")
    second = assemble_release(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        bundle_output_path=tmp_path / "second-bundle.json",
        archive_output_path=archive_path,
        release_id="pilot-20261005-004",
        now=NOW,
    )
    assert second["status"] == "blocked"
    assert second["archive_status"] == "blocked"
    assert archive_path.read_text(encoding="utf-8") == archive_before


def test_summary_contains_status_and_hashes_but_no_paths_or_payload(tmp_path):
    evidence_dir, readiness_path, preflight_path, manifest_path = _inputs(tmp_path)
    result = assemble_release(
        target="pilot",
        readiness_report_path=readiness_path,
        preflight_report_path=preflight_path,
        evidence_dir=evidence_dir,
        intake_manifest_path=manifest_path,
        bundle_output_path=tmp_path / "bundle.json",
        archive_output_path=tmp_path / "archive.json",
        release_id="pilot-20261005-005",
        now=NOW,
    )
    rendered = json.dumps(result, ensure_ascii=False)
    assert result["status"] == "passed"
    assert result["bundle_verification_hash"]
    assert result["archive_hash"]
    assert str(tmp_path) not in rendered
    assert "customer-sandbox" not in rendered
    assert "oidc-run-001" not in rendered


def test_cli_rejects_duplicate_archive_artifact_kind(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv",
        [
            "customer_pilot_release",
            "--readiness-report",
            str(tmp_path / "readiness.json"),
            "--preflight-report",
            str(tmp_path / "preflight.json"),
            "--evidence-dir",
            str(tmp_path / "evidence"),
            "--intake-manifest",
            str(tmp_path / "manifest.json"),
            "--bundle-output",
            str(tmp_path / "bundle.json"),
            "--archive-artifact",
            "preflight=one.json",
            "--archive-artifact",
            "preflight=two.json",
            "--strict",
        ],
    )
    assert main() == 1
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "invalid"
    assert "唯一 KIND=PATH" in output["failures"][0]
