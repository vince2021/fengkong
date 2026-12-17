"""Observe test inputs without retaining source contents, host paths or secrets."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import UUID

SOURCE_POLICY = "postgres-release-inputs-v1"
CONTEXT_VERSION = "postgres-execution-context-v1"
DIRECTORIES = ("backend", "rating", "scripts", "migrations", "tests", "data", "frontend/src", "frontend/public", "deploy")
FILES = ("requirements.txt", "requirements-dev.txt", "alembic.ini", "compose.yaml", ".dockerignore",
         "frontend/package.json", "frontend/package-lock.json", "frontend/index.html",
         "frontend/vite.config.ts", "frontend/tsconfig.json", "frontend/tsconfig.app.json", "frontend/tsconfig.node.json")
EXTENSIONS = {".py", ".json", ".yaml", ".yml", ".ini", ".toml", ".txt", ".sql", ".ts", ".tsx", ".js", ".cjs", ".mjs", ".css", ".html", ".svg"}
_HASH = re.compile(r"[a-f0-9]{64}\Z")
_COMMIT = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})\Z")
_CONTEXT_FIELDS = {"schema_version", "run_id", "started_at", "completed_at", "source_before", "source_after"}
_SOURCE_FIELDS = {"policy", "file_count", "source_tree_hash", "observed_commit_sha", "tracked_inputs_clean"}


def observe_source(root: Path) -> dict:
    root = root.resolve(strict=True)
    paths = set()
    for name in DIRECTORIES:
        directory = root / name
        if directory.is_symlink():
            raise ValueError("source_symlink")
        if not directory.exists():
            continue
        for base, dirs, names in os.walk(directory, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in {"__pycache__", "node_modules", ".pytest_cache", "uploads", "reports", "dist"})
            if any((Path(base) / d).is_symlink() for d in dirs):
                raise ValueError("source_symlink")
            for name in names:
                path = Path(base) / name
                if path.suffix in EXTENSIONS:
                    paths.add(path)
    paths.update(root / name for name in FILES if (root / name).exists() or (root / name).is_symlink())
    workflow = root.parent / ".github/workflows/platform-quality.yml"
    if any(parent.is_symlink() for parent in (root / "frontend", workflow.parent, workflow.parent.parent)):
        raise ValueError("source_symlink")
    entries = []
    for path in sorted(paths):
        if path.is_symlink() or not path.is_file():
            raise ValueError("source_not_regular")
        entries.append([path.relative_to(root).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()])
    if workflow.exists() or workflow.is_symlink():
        if workflow.is_symlink() or not workflow.is_file():
            raise ValueError("source_not_regular")
        entries.append(["repository-quality-workflow", hashlib.sha256(workflow.read_bytes()).hexdigest()])
    if not entries:
        raise ValueError("source_empty")
    commit, clean = None, None
    try:
        commit_result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=True)
        observed = commit_result.stdout.strip()
        if _COMMIT.fullmatch(observed):
            commit = observed
            status = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all", "--",
                                     *DIRECTORIES, *FILES, "../.github/workflows/platform-quality.yml"],
                                    capture_output=True, text=True, timeout=10, check=True)
            clean = not bool(status.stdout.strip())
            # Ignored but executable inputs must not inherit a clean checkout's
            # commit identity. Status alone does not report ignored files.
            tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "-z", "--",
                                      *DIRECTORIES, *FILES, "../.github/workflows/platform-quality.yml"],
                                     capture_output=True, text=True, timeout=10, check=True)
            expected = {path.relative_to(root).as_posix() for path in paths}
            if workflow.exists():
                expected.add("../.github/workflows/platform-quality.yml")
            clean = clean and expected.issubset(set(tracked.stdout.split("\0")))
    except (OSError, subprocess.SubprocessError):
        clean = None
    return {"policy": SOURCE_POLICY, "file_count": len(entries),
            "source_tree_hash": hashlib.sha256(json.dumps(entries, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest(),
            "observed_commit_sha": commit, "tracked_inputs_clean": clean}


def context_error(context: object, *, now: datetime | None = None, max_age: timedelta | None = None) -> str | None:
    if not isinstance(context, dict) or set(context) != _CONTEXT_FIELDS or context.get("schema_version") != CONTEXT_VERSION:
        return "postgres_execution_context_missing"
    try:
        if not isinstance(context.get("run_id"), str) or str(UUID(context["run_id"])) != context["run_id"]:
            return "postgres_execution_run_id_invalid"
    except ValueError:
        return "postgres_execution_run_id_invalid"
    try:
        start = datetime.fromisoformat(context["started_at"])
        end = datetime.fromisoformat(context["completed_at"])
        if start.tzinfo is None or end.tzinfo is None or end < start:
            return "postgres_execution_time_invalid"
    except (KeyError, TypeError, ValueError):
        return "postgres_execution_time_invalid"
    for key in ("source_before", "source_after"):
        source = context.get(key)
        if (not isinstance(source, dict) or set(source) != _SOURCE_FIELDS or source.get("policy") != SOURCE_POLICY
                or type(source.get("file_count")) is not int or source["file_count"] <= 0
                or not isinstance(source.get("source_tree_hash"), str) or not _HASH.fullmatch(source["source_tree_hash"])
                or (source.get("observed_commit_sha") is not None and (not isinstance(source["observed_commit_sha"], str) or not _COMMIT.fullmatch(source["observed_commit_sha"])))
                or (source.get("tracked_inputs_clean") is not None and type(source["tracked_inputs_clean"]) is not bool)):
            return "postgres_execution_source_invalid"
    if context["source_before"] != context["source_after"]:
        return "postgres_execution_source_changed"
    if now is not None:
        if now.tzinfo is None or start > now + timedelta(minutes=5) or end > now + timedelta(minutes=5):
            return "postgres_execution_time_future"
        if max_age is not None and now - end > max_age:
            return "postgres_execution_expired"
    return None


def release_context_error(context: object, *, commit_sha: object, now: datetime | None = None,
                          max_age: timedelta | None = None) -> str | None:
    """Recheck the execution facts both at ingestion and at release review."""
    error = context_error(context, now=now, max_age=max_age)
    if error:
        return error
    source = context["source_after"]
    if source["tracked_inputs_clean"] is not True:
        return "postgres_execution_source_not_clean"
    if not source["observed_commit_sha"] or source["observed_commit_sha"] != commit_sha:
        return "postgres_execution_commit_mismatch"
    return None
