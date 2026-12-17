"""Local CLI rehearsal with synthetic adapter and release-gate inputs."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from scripts.customer_evidence_runner import runner_summary_hash
from scripts.evidence_envelope import build_envelope
from scripts.verify_release_bundle import json_hash
from test_customer_evidence_runner import _adapter, _config, backup_payload
from test_verify_release_bundle import _preflight, _preflight_row, _readiness, passing_payload


def test_release_evidence_cli_keeps_customer_attempt_through_archive(tmp_path):
    def cli(module, *args, expected=0):
        result = subprocess.run(
            [sys.executable, "-m", f"scripts.{module}", *map(str, args)],
            cwd=Path(__file__).resolve().parents[1], env={},
            text=True, capture_output=True, timeout=30,
        )
        assert result.returncode == expected, result.stdout + result.stderr

    def write(path, value):
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))

    config = _config()
    config["adapters"]["backup"] = _adapter(backup_payload())
    config["deployment_identity"]["commit_sha"] = config["commit_sha"] = "a" * 40
    tenant, batch, attempt = (config[key] for key in ("tenant_id", "release_batch_id", "execution_id"))
    run = tmp_path / "run"
    cli("customer_evidence_runner", "--config", write(tmp_path / "runner.json", config), "--output-dir", run)
    evidence = run / "evidence"
    summary_path = run / "runner-summary.json"
    manifest_path = evidence / "intake-manifest.json"
    summary, manifest = read(summary_path), read(manifest_path)
    assert summary["release_authorized"] is False
    assert summary["execution_id"] == manifest["execution_id"] == attempt
    assert set(manifest["accepted"]) == {"oidc", "workspace", "backup"}

    now = datetime.now(timezone.utc).replace(microsecond=0)
    readiness = _readiness(manifest["manifest_hash"], generated_at=now, tenant_id=tenant, release_batch_id=batch)
    postgres = passing_payload(completed_at=now)
    pg_check = next(check for check in readiness["checks"] if check["key"] == "postgres_business")
    postgres["execution_context"] = pg_check["observed"]["execution_context"]
    pg_envelope = build_envelope(postgres, source="synthetic-test", commit_sha=config["commit_sha"],
                                 generated_at=now.isoformat(), tenant_id=tenant, release_batch_id=batch)
    pg_check["provenance"] = pg_envelope["provenance"]
    pg_path = write(evidence / "postgres-business-regression.json", pg_envelope)
    readiness_path = write(tmp_path / "readiness.json", readiness)
    preflight = _preflight(tenant_id=tenant, release_batch_id=batch)
    preflight.update(execution_id=attempt, generated_at=now.isoformat())
    _preflight_row(preflight, "release_readiness")["observed"] = {"readiness_report_hash": json_hash(readiness)}
    _preflight_row(preflight, "evidence_intake")["observed"] = {
        "manifest_hash": manifest["manifest_hash"], "execution_id": attempt,
    }
    preflight["report_hash"] = json_hash({k: v for k, v in preflight.items() if k != "report_hash"})
    preflight_path = write(tmp_path / "preflight.json", preflight)

    inputs = {"preflight": preflight_path, "intake-manifest": manifest_path,
              "customer-runner-summary": summary_path, "postgres-business": pg_path}
    artifact_args = [arg for kind, path in inputs.items() for arg in ("--artifact", f"{kind}={path}")]
    custody = tmp_path / "custody.json"
    cli("customer_artifact_custody", "--custody-id", "synthetic-504", "--received-by", "test-operator",
        "--release-batch-id", batch, "--execution-id", attempt, "--artifact", f"readiness={readiness_path}",
        *artifact_args, "--output", custody, "--strict")
    bundle, archive = tmp_path / "bundle.json", tmp_path / "archive.json"
    common = ["--readiness-report", readiness_path, "--tenant-id", tenant, "--strict"]
    references = ["--preflight-report", preflight_path, "--intake-manifest", manifest_path,
                  "--evidence-dir", evidence, "--customer-runner-summary", summary_path, "--custody-manifest", custody]
    cli("verify_release_bundle", *common, *references, "--output", bundle)
    cli("release_bundle_archive", *common, "--bundle-verification", bundle, "--release-id", "synthetic-504",
        *artifact_args, "--artifact", f"custody={custody}", "--output", archive)
    report_args = [*common, *references, "--bundle-verification", bundle, "--archive-manifest", archive,
                   "--release-batch-id", batch]
    report = tmp_path / "reconciliation.json"
    cli("reconcile_release_evidence", *report_args, "--output", report)
    assert read(report)["status"] == "passed"
    assert read(custody)["execution_id"] == read(archive)["execution_id"] == read(report)["execution_id"] == attempt

    blocked = tmp_path / "blocked.json"
    cli("reconcile_release_evidence", *report_args, "--execution-id", "superseded-attempt",
        "--output", blocked, expected=1)
    assert read(blocked)["status"] == "blocked"
    assert any("execution_id" in failure for failure in read(blocked)["failures"])

    # Recompute the file and bundle hashes so the failures come from the
    # runner's content, without any stale archive or custody hashes.
    changed_summary = dict(summary, execution_id="older-attempt", intake_manifest_hash="0" * 64,
                           adapters=[{"kind": ["oidc"], "status": "completed"}])
    changed_summary["summary_hash"] = runner_summary_hash(changed_summary)
    changed_summary_path = write(tmp_path / "inconsistent-summary.json", changed_summary)
    changed_bundle = read(bundle)
    changed_bundle["artifacts"]["customer_runner_summary_hash"] = json_hash(changed_summary)
    changed_bundle["artifacts"]["custody_manifest_hash"] = None
    changed_bundle["verification_hash"] = json_hash({
        key: value for key, value in changed_bundle.items() if key != "verification_hash"
    })
    changed_bundle_path = write(tmp_path / "inconsistent-bundle.json", changed_bundle)
    cli("reconcile_release_evidence", *common, "--preflight-report", preflight_path,
        "--intake-manifest", manifest_path, "--evidence-dir", evidence,
        "--customer-runner-summary", changed_summary_path, "--bundle-verification", changed_bundle_path,
        "--release-batch-id", batch, "--output", blocked, expected=1)
    rejected = read(blocked)
    assert rejected["status"] == "blocked"
    assert rejected["artifacts"]["customer-runner-summary"]["match"] is True
    assert any("runner summary execution_id 与来源" in failure for failure in rejected["failures"])
    assert any("runner summary intake_manifest_hash 与 intake manifest" in failure for failure in rejected["failures"])
    assert any("runner summary adapters 集合" in failure for failure in rejected["failures"])
