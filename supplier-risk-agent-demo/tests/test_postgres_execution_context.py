"""Source identity and execution freshness, without customer infrastructure."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess

import pytest

from scripts.postgres_execution_context import context_error, observe_source
from scripts.postgres_business_evidence import execution_error
from scripts.evidence_envelope import build_envelope
from scripts.pilot_readiness import build_report
from tests.test_postgres_business_evidence import passing_payload

NOW = datetime(2026, 11, 5, 8, tzinfo=timezone.utc)
COMMIT = "a" * 40


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repository(tmp_path):
    repo = tmp_path / "repository"
    root = repo / "project"
    (root / "backend").mkdir(parents=True)
    (root / "backend/core.py").write_text('TOKEN = "private-source-value"\n')
    (repo / ".github/workflows").mkdir(parents=True)
    (repo / ".github/workflows/platform-quality.yml").write_text("name: quality\n")
    (repo / ".gitignore").write_text("ignored.py\n*.db\n__pycache__/\nuploads/\nreports/\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=Synthetic QA", "-c", "user.email=qa@example.invalid", "commit", "-qm", "fixture")
    return root


def test_observer_tracks_actual_commit_and_ignored_executable_inputs(repository):
    original = observe_source(repository)
    assert original["tracked_inputs_clean"] is True
    assert original["observed_commit_sha"] == git(repository, "rev-parse", "HEAD")
    assert original["file_count"] == 2
    encoded = json.dumps(original)
    assert "private-source-value" not in encoded and str(repository) not in encoded
    (repository / "backend/ignored.py").write_text("pass\n")
    assert git(repository, "status", "--porcelain") == ""
    observed = observe_source(repository)
    assert observed["tracked_inputs_clean"] is False
    assert observed["source_tree_hash"] != original["source_tree_hash"]


@pytest.mark.parametrize("operation", ["content", "add", "delete", "rename", "workflow"])
def test_relevant_mutations_change_hash_and_clean_state(repository, operation):
    original = observe_source(repository)
    source = repository / "backend/core.py"
    if operation == "content":
        source.write_text("changed = True\n")
    elif operation == "add":
        (repository / "backend/extra.py").write_text("pass\n")
    elif operation == "delete":
        source.unlink()
    elif operation == "rename":
        source.rename(source.with_name("renamed.py"))
    else:
        (repository.parent / ".github/workflows/platform-quality.yml").write_text("name: changed\n")
    observed = observe_source(repository)
    assert observed["source_tree_hash"] != original["source_tree_hash"]
    assert observed["tracked_inputs_clean"] is False


def test_runtime_and_unrelated_documents_are_not_hashed(repository):
    original = observe_source(repository)
    for name in ("backend/state.db", "backend/__pycache__/compiled.py", "data/uploads/private.json", "data/reports/report.json", "docs/notes.md"):
        path = repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("private-runtime-material")
    assert observe_source(repository) == original


@pytest.mark.parametrize("target", ["backend/core.py", "backend/link", "frontend", "workflow-parent"])
def test_symlink_inputs_are_rejected(repository, tmp_path, target):
    external = tmp_path / "outside"
    external.mkdir()
    (external / "core.py").write_text("private-source-value")
    if target == "workflow-parent":
        workflow_dir = repository.parent / ".github/workflows"
        (workflow_dir / "platform-quality.yml").unlink()
        workflow_dir.rmdir()
        workflow_dir.symlink_to(external, target_is_directory=True)
    else:
        link = repository / target
        if link.exists():
            link.unlink()
        link.symlink_to(external / "core.py" if target.endswith(".py") else external)
    with pytest.raises(ValueError, match="source_"):
        observe_source(repository)


def test_missing_git_identity_cannot_be_release_ready(tmp_path):
    root = tmp_path / "non-repository"
    (root / "backend").mkdir(parents=True)
    (root / "backend/main.py").write_text("pass\n")
    source = observe_source(root)
    assert source["observed_commit_sha"] is None and source["tracked_inputs_clean"] is None
    payload = passing_payload(completed_at=NOW)
    payload["execution_context"].update(source_before=source, source_after=copy.deepcopy(source))
    assert execution_error(payload) is None  # Execution is distinct from release provenance.
    assert readiness(tmp_path, payload)["reason"] == "postgres_execution_source_not_clean"


def readiness(tmp_path, payload, commit=COMMIT):
    (tmp_path / "postgres-business-regression.json").write_text(json.dumps(build_envelope(
        payload, source="synthetic-test", commit_sha=commit, generated_at=NOW.isoformat())))
    return next(row for row in build_report(tmp_path, now=NOW)["checks"] if row["key"] == "postgres_business")


@pytest.mark.parametrize("key", ["policy", "file_count", "source_tree_hash", "observed_commit_sha", "tracked_inputs_clean"])
def test_missing_source_fields_rejected_without_crashing(tmp_path, key):
    payload = passing_payload(completed_at=NOW)
    for source in ("source_before", "source_after"):
        payload["execution_context"][source].pop(key)
    assert execution_error(payload) == "postgres_execution_source_invalid"
    assert readiness(tmp_path, payload)["status"] == "invalid"


@pytest.mark.parametrize("mutation,expected", [
    ("uuid", "postgres_execution_run_id_invalid"),
    ("naive", "postgres_execution_time_invalid"),
    ("reverse", "postgres_execution_time_invalid"),
    ("malformed", "postgres_execution_time_invalid"),
    ("missing_time", "postgres_execution_context_missing"),
    ("extra_context", "postgres_execution_context_missing"),
    ("changed_hash", "postgres_execution_source_changed"),
    ("changed_commit", "postgres_execution_source_changed"),
    ("boolean_count", "postgres_execution_source_invalid"),
    ("extra_source", "postgres_execution_source_invalid"),
    ("bad_commit", "postgres_execution_source_invalid"),
    ("dirty_type", "postgres_execution_source_invalid"),
])
def test_malformed_or_changed_execution_cannot_be_accepted(tmp_path, mutation, expected):
    payload = passing_payload(completed_at=NOW)
    context = payload["execution_context"]
    if mutation == "uuid": context["run_id"] = "not-a-uuid"
    elif mutation == "naive": context["started_at"] = "2026-11-05T08:00:00"
    elif mutation == "reverse": context["started_at"] = (NOW + timedelta(seconds=1)).isoformat()
    elif mutation == "malformed": context["completed_at"] = 123
    elif mutation == "missing_time": context.pop("completed_at")
    elif mutation == "extra_context": context["private"] = "must-not-project"
    elif mutation == "changed_hash": context["source_after"]["source_tree_hash"] = "b" * 64
    elif mutation == "changed_commit": context["source_after"]["observed_commit_sha"] = "b" * 40
    elif mutation == "boolean_count": context["source_after"]["file_count"] = True
    elif mutation == "extra_source": context["source_after"]["private"] = "must-not-project"
    elif mutation == "bad_commit": context["source_after"]["observed_commit_sha"] = "arbitrary-reference"
    elif mutation == "dirty_type": context["source_after"]["tracked_inputs_clean"] = 1
    assert execution_error(payload) == expected
    assert readiness(tmp_path, payload)["status"] == "invalid"


@pytest.mark.parametrize("age,expected", [(timedelta(days=8), "postgres_execution_expired"),
                                          (timedelta(minutes=-6), "postgres_execution_time_future")])
def test_fresh_envelope_cannot_refresh_actual_execution(tmp_path, age, expected):
    payload = passing_payload(completed_at=NOW-age)
    assert execution_error(payload) is None
    assert readiness(tmp_path, payload)["reason"] == expected


@pytest.mark.parametrize("clean", [False, None])
def test_dirty_or_unobserved_source_is_execution_only(tmp_path, clean):
    payload = passing_payload(completed_at=NOW)
    for source in ("source_before", "source_after"):
        payload["execution_context"][source]["tracked_inputs_clean"] = clean
    assert execution_error(payload) is None
    assert readiness(tmp_path, payload)["reason"] == "postgres_execution_source_not_clean"


def test_commit_rewrap_is_rejected_and_matching_context_is_recorded(tmp_path):
    payload = passing_payload(completed_at=NOW)
    assert readiness(tmp_path, payload, commit="b"*40)["reason"] == "postgres_execution_commit_mismatch"
    accepted = readiness(tmp_path, payload)
    assert accepted["status"] == "passed"
    assert accepted["observed"]["execution_context"] == payload["execution_context"]
    assert context_error(payload["execution_context"], now=NOW, max_age=timedelta(hours=168)) is None


def test_legacy_report_is_rejected_without_rewriting_it(tmp_path):
    payload = passing_payload(completed_at=NOW)
    payload["schema_version"] = "postgres-business-regression-v1"
    payload.pop("execution_context")
    frozen = copy.deepcopy(payload)
    assert execution_error(payload) is not None
    assert readiness(tmp_path, payload)["status"] == "invalid"
    assert payload == frozen
