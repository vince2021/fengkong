"""Receive a pinned GitHub Actions artifact without trusting its archive paths.

GitHub.com / same-repository transport only. This verifies transport and intake,
not optional delivery receipts or release authorization; the existing gate must
still verify those contracts. No customer code is executed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile
import zlib

from backend.evidence_signing_trust import load_trust_directory
from scripts.customer_artifact_request import (
    ADAPTER_CONFIG_KINDS, CUSTOMER_EVIDENCE_FILE_OPTIONS, OPTIONAL_FILES, REQUEST_VERSION, ReceptionError, _REFERENCE, _SHA256, _require,
    customer_evidence_artifact_name, load_request, valid_adapter_config_expectations, validate_request,
)
from scripts.customer_execution_receipt import normalize_deployment_identity
from scripts.customer_evidence_runner import verify_runner_summary
from scripts.final_release_acceptance import DEFAULT_DELIVERY_MAX_AGE_HOURS, valid_delivery_max_age
from scripts.evidence_envelope import read_evidence_json
from scripts.intake_customer_evidence import (
    BACKUP_MIGRATION_MISMATCH, INTAKE_AFTER_ARTIFACT_CREATION, INTAKE_EVIDENCE_EXPIRED, OUTPUT_FILES, REQUIRED_BY_TARGET, _publish_directory_exclusive, validate_intake_manifest,
)
from scripts.release_workflow_options import load_release_options
from scripts.verify_release_artifact_safety import verify_artifacts


RECEIPT_VERSION = "customer-artifact-reception-v1"
_MAX_ARCHIVE = 16 * 1024 * 1024
_MAX_FILE = 2 * 1024 * 1024
_ALLOWED_FILES = {"evidence/intake-manifest.json", *OPTIONAL_FILES.values(),
                  *(f"evidence/{name}" for name in OUTPUT_FILES.values())}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubArtifactClient:
    """Bounded reads; credentials are sent only to the fixed GitHub API host."""

    def __init__(self, repository: str, token: str):
        _require(isinstance(repository, str) and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository), "repository_invalid")
        _require(bool(token) and "\n" not in token and "\r" not in token, "github_credential_missing")
        self.repository = repository
        self._token = token
        self._opener = build_opener(_NoRedirect())

    def _read(self, url: str, *, authenticated: bool, limit: int) -> tuple[bytes | None, str | None]:
        parsed = urlsplit(url)
        _require(parsed.scheme == "https" and not parsed.username and not parsed.password and parsed.port in (None, 443), "download_url_invalid")
        if authenticated:
            _require(parsed.hostname == "api.github.com", "download_host_invalid")
        else:
            host = parsed.hostname or ""
            _require(host.endswith(".blob.core.windows.net") or host == "objects.githubusercontent.com", "download_host_invalid")
        headers = {"User-Agent": "risk-platform-customer-artifact-receiver", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        if authenticated:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            response = self._opener.open(Request(url, headers=headers), timeout=30)
        except HTTPError as exc:
            try:
                if exc.code == 302 and authenticated:
                    location = exc.headers.get("Location")
                    _require(isinstance(location, str) and bool(location), "download_redirect_invalid")
                    return None, location
                raise ReceptionError("github_http_error") from None
            finally:
                exc.close()
        except (URLError, OSError, ValueError):
            raise ReceptionError("github_transport_error") from None
        with response:
            length = response.headers.get("Content-Length")
            if length is not None:
                _require(isinstance(length, str) and re.fullmatch(r"[0-9]{1,20}", length), "github_response_length_invalid")
                _require(int(length) <= limit, "github_response_too_large")
            try:
                data = response.read(limit + 1)
            except (HTTPException, OSError):
                raise ReceptionError("github_transport_error") from None
            _require(len(data) <= limit, "github_response_too_large")
            _require(length is None or len(data) == int(length), "github_response_incomplete")
            return data, None

    def metadata(self, suffix: str) -> dict[str, Any]:
        data, redirect = self._read(f"https://api.github.com/repos/{self.repository}/actions/{suffix}", authenticated=True, limit=_MAX_FILE)
        _require(redirect is None and data is not None, "github_metadata_redirect_invalid")
        try:
            value = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            raise ReceptionError("github_metadata_invalid") from None
        _require(isinstance(value, dict), "github_metadata_invalid")
        return value

    def archive(self, artifact_id: int) -> bytes:
        data, redirect = self._read(f"https://api.github.com/repos/{self.repository}/actions/artifacts/{artifact_id}/zip", authenticated=True, limit=_MAX_ARCHIVE)
        if redirect is not None:
            # No Authorization header and no automatic redirects on the blob hop.
            data, second_redirect = self._read(redirect, authenticated=False, limit=_MAX_ARCHIVE)
            _require(second_redirect is None, "download_redirect_invalid")
        _require(data is not None, "github_archive_missing")
        return data


def _time(value: Any) -> datetime:
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        _require(result.tzinfo is not None, "artifact_time_invalid")
        return result
    except ValueError:
        raise ReceptionError("artifact_time_invalid") from None


def _verify_run_scope(run: dict, request: dict, *, repository: str, workflow_id: int, commit_sha: str) -> None:
    _require(run.get("id") == request["run_id"] and run.get("run_attempt") == request["run_attempt"], "run_identity_mismatch")
    _require(run.get("workflow_id") == workflow_id, "workflow_not_trusted")
    _require(run.get("event") == "workflow_dispatch", "run_event_not_trusted")
    for field in ("repository", "head_repository"):
        _require(isinstance(run.get(field), dict) and run[field].get("full_name") == repository, "run_repository_mismatch")
    _require(run.get("head_sha") == commit_sha, "run_commit_mismatch")


class RunNotSuccessful(ReceptionError):
    def __init__(self, state: str):
        super().__init__("run_not_successful")
        self.state = state


def _run_state(run: dict) -> str:
    status, conclusion = run.get("status"), run.get("conclusion")
    if status == "completed" and conclusion == "success":
        return "successful"
    if status in ("queued", "in_progress", "requested", "waiting", "pending") and conclusion is None:
        return "pending"
    if status == "completed" and conclusion in (
        "action_required", "cancelled", "failure", "neutral", "skipped", "stale", "startup_failure", "timed_out",
    ):
        return "completed_without_success"
    return "unconfirmed"


def _verify_artifact_origin(run: dict, artifact: dict, request: dict, *, commit_sha: str, now: datetime) -> None:
    _require(artifact.get("id") == request["artifact_id"] and artifact.get("name") == request["artifact_name"], "artifact_identity_mismatch")
    _require(artifact.get("expired") is False, "artifact_expired")
    _require(artifact.get("digest") == "sha256:" + request["archive_sha256"], "artifact_digest_mismatch")
    source_run = artifact.get("workflow_run")
    _require(isinstance(source_run, dict) and source_run.get("id") == request["run_id"] and source_run.get("head_sha") == commit_sha, "artifact_run_mismatch")
    size = artifact.get("size_in_bytes")
    _require(type(size) is int and 0 < size <= _MAX_ARCHIVE, "artifact_size_invalid")
    started, created, finished = (_time(value) for value in (run.get("run_started_at"), artifact.get("created_at"), run.get("updated_at")))
    _require(started <= created <= finished <= now + timedelta(minutes=5) and now - created <= timedelta(hours=168), "artifact_attempt_or_time_mismatch")


def fetch_pinned_archive_with_origin(request: Any, *, repository: str, workflow_id: int, commit_sha: str,
                                     release_batch_id: str, client: GitHubArtifactClient, now: datetime) -> tuple[bytes, datetime]:
    """Return bytes and creation time from the same verified artifact metadata."""
    request = validate_request(request)
    _require(type(workflow_id) is int and workflow_id > 0, "trusted_workflow_missing")
    _require(isinstance(commit_sha, str) and re.fullmatch(r"[a-f0-9]{40}", commit_sha), "commit_invalid")
    _require(request["release_batch_id"] == release_batch_id, "release_batch_mismatch")
    latest_run = client.metadata(f"runs/{request['run_id']}")
    run = client.metadata(f"runs/{request['run_id']}/attempts/{request['run_attempt']}")
    for source in (latest_run, run):
        _verify_run_scope(source, request, repository=repository, workflow_id=workflow_id, commit_sha=commit_sha)
    latest_state, attempt_state = _run_state(latest_run), _run_state(run)
    if (latest_state, attempt_state) != ("successful", "successful"):
        raise RunNotSuccessful(attempt_state if latest_state == attempt_state else "unconfirmed")
    artifact = client.metadata(f"artifacts/{request['artifact_id']}")
    for source in (latest_run, run):
        _verify_artifact_origin(source, artifact, request, commit_sha=commit_sha, now=now)
    archive = client.archive(request["artifact_id"])
    _require(0 < len(archive) <= _MAX_ARCHIVE and hashlib.sha256(archive).hexdigest() == request["archive_sha256"], "archive_digest_mismatch")
    return archive, _time(artifact["created_at"])


def fetch_pinned_archive(request: Any, *, repository: str, workflow_id: int, commit_sha: str,
                         release_batch_id: str, client: GitHubArtifactClient, now: datetime) -> bytes:
    """Verify one immutable transport reference before exposing archive bytes."""
    archive, _ = fetch_pinned_archive_with_origin(request, repository=repository, workflow_id=workflow_id,
                                                   commit_sha=commit_sha, release_batch_id=release_batch_id,
                                                   client=client, now=now)
    return archive


def extract_fixed_files(archive: bytes, stage: Path, *, allowed_files: set[str], required_files: set[str]) -> dict[str, Path]:
    """Extract a caller-owned fixed file contract, never archive-chosen paths."""
    _require(0 < len(archive) <= _MAX_ARCHIVE, "archive_size_invalid")
    _require(required_files <= allowed_files and all(
        name and not name.startswith("/") and "\\" not in name and all(part not in {"", ".", ".."} for part in name.split("/"))
        for name in allowed_files
    ), "archive_contract_invalid")
    directories = {
        "/".join(name.split("/")[:index]) + "/"
        for name in allowed_files
        for index in range(1, len(name.split("/")))
    }
    paths = {}
    seen = set()
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            entries = zipped.infolist()
            _require(len(entries) <= len(allowed_files) + len(directories), "archive_entries_invalid")
            for entry in entries:
                _require(entry.filename not in seen, "archive_entry_unsafe")
                seen.add(entry.filename)
                mode = entry.external_attr >> 16
                _require(not entry.flag_bits & 1 and not stat.S_ISLNK(mode), "archive_entry_unsafe")
                if entry.is_dir():
                    _require(entry.filename in directories and stat.S_IFMT(mode) in (0, stat.S_IFDIR), "archive_entry_unsafe")
                    continue
                _require(entry.filename in allowed_files and entry.filename not in paths, "archive_entry_unsafe")
                _require(stat.S_IFMT(mode) in (0, stat.S_IFREG) and 0 < entry.file_size <= _MAX_FILE, "archive_entry_unsafe")
                path = stage / entry.filename
                path.parent.mkdir(parents=True, exist_ok=True)
                with zipped.open(entry) as source:
                    value = source.read(_MAX_FILE + 1)
                _require(len(value) == entry.file_size and len(value) <= _MAX_FILE, "archive_entry_size_invalid")
                with path.open("xb") as dest:
                    dest.write(value)
                paths[entry.filename] = path
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error):
        raise ReceptionError("archive_invalid") from None
    _require(required_files <= set(paths), "archive_required_files_missing")
    return paths


def _extract(archive: bytes, stage: Path) -> dict[str, Path]:
    paths = extract_fixed_files(archive, stage, allowed_files=_ALLOWED_FILES, required_files=set())
    _require("evidence/intake-manifest.json" in paths, "intake_missing")
    return paths


def receive_customer_artifact(
    request: Any, output_dir: Path, *, repository: str, workflow_id: int, commit_sha: str,
    tenant_id: str, target: str, release_batch_id: str, trust_directory_path: Path,
    expected_trust_directory_hash: str, deployment_identity: dict | None = None,
    token: str = "", client: GitHubArtifactClient | None = None, now: datetime | None = None,
    max_age_hours: int = DEFAULT_DELIVERY_MAX_AGE_HOURS,
    expected_adapter_config_hashes: dict[str, str] | None = None,
) -> dict[str, Any]:
    _require(valid_delivery_max_age(max_age_hours), "reception_max_age_invalid")
    _require(expected_adapter_config_hashes is None or valid_adapter_config_expectations(expected_adapter_config_hashes),
             "adapter_config_expectation_invalid")
    expected_configs = dict(expected_adapter_config_hashes or {})
    request = validate_request(request)
    # Keep the historical exact name readable; both paths still verify the
    # current attempt, creation time, digest and signed manifest.
    _require(request["artifact_name"] in (
        "customer-evidence", customer_evidence_artifact_name(request["run_id"], request["run_attempt"]),
    ), "customer_evidence_artifact_name_invalid")
    _require(type(workflow_id) is int and workflow_id > 0, "trusted_workflow_missing")
    _require(target in REQUIRED_BY_TARGET, "target_invalid")
    _require(isinstance(tenant_id, str) and _REFERENCE.fullmatch(tenant_id), "tenant_invalid")
    _require(isinstance(commit_sha, str) and re.fullmatch(r"[a-f0-9]{40}", commit_sha), "commit_invalid")
    _require(release_batch_id == request["release_batch_id"], "release_batch_mismatch")
    _require(isinstance(expected_trust_directory_hash, str) and _SHA256.fullmatch(expected_trust_directory_hash), "trust_anchor_missing")
    try:
        directory = load_trust_directory(trust_directory_path, expected_hash=expected_trust_directory_hash)
    except (ValueError, UnicodeDecodeError):
        raise ReceptionError("trust_directory_invalid") from None
    if target == "production" or deployment_identity is not None:
        deployment_identity, failures = normalize_deployment_identity(deployment_identity)
        _require(not failures and deployment_identity is not None and deployment_identity["commit_sha"] == commit_sha, "deployment_identity_invalid")
    _require(not output_dir.exists() and not output_dir.is_symlink(), "output_already_exists")
    current = now or datetime.now(timezone.utc)
    client = client or GitHubArtifactClient(repository, token)
    archive, artifact_created_at = fetch_pinned_archive_with_origin(
        request, repository=repository, workflow_id=workflow_id, commit_sha=commit_sha,
        release_batch_id=release_batch_id, client=client, now=current,
    )
    # GitHub timestamps may only identify the creation second. Permit evidence
    # within that same second, while rejecting times in a later second.
    artifact_cutoff = artifact_created_at.replace(microsecond=0) + timedelta(seconds=1)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".customer-artifact-", dir=output_dir.parent) as temp:
        stage = Path(temp) / "received"
        stage.mkdir()
        paths = _extract(archive, stage)
        _require(verify_artifacts(paths)["status"] == "passed", "artifact_safety_failed")
        manifest = read_evidence_json(paths["evidence/intake-manifest.json"].read_text(encoding="utf-8"))
        intake_diagnostics: set[str] = set()
        valid, _ = validate_intake_manifest(
            manifest, stage / "evidence", target=target, now=current, max_age_hours=max_age_hours,
            diagnostic_codes=intake_diagnostics, generated_before=artifact_cutoff,
            expected_commit_sha=commit_sha, expected_tenant_id=tenant_id, expected_release_batch_id=release_batch_id,
            # A pinned GitHub artifact always has a unique workflow attempt.
            # Bind the intake manifest to it even for evidence-only archives;
            # otherwise a legacy manifest without execution_id could let a
            # prior retry enter the current release directory.
            expected_execution_id=f"gha-{request['run_id']}-{request['run_attempt']}",
            expected_backup_migration_head=(deployment_identity or {}).get("migration_head"),
            trusted_directory=directory, require_trusted_signature=True,
        )
        if not valid:
            reason = next((code for code in (INTAKE_AFTER_ARTIFACT_CREATION, INTAKE_EVIDENCE_EXPIRED, BACKUP_MIGRATION_MISMATCH)
                           if code in intake_diagnostics), "intake_verification_failed")
            raise ReceptionError(reason)
        # Runner-produced artifacts carry a redacted, self-hashed summary. It
        # is optional for legacy evidence-only archives, but when present it
        # must be bound to the same intake scope and completed adapter set.
        accepted_kinds = {entry["kind"] for entry in manifest["entries"] if entry["status"] == "accepted"}
        summary_path = paths.get("runner-summary.json")
        reported_configs = {}
        if summary_path is not None:
            try:
                runner_summary = read_evidence_json(summary_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                raise ReceptionError("runner_summary_invalid") from None
            summary_valid, _ = verify_runner_summary(
                runner_summary,
                expected_target=target,
                expected_tenant_id=tenant_id,
                expected_release_batch_id=release_batch_id,
                expected_commit_sha=commit_sha,
                expected_manifest_hash=manifest["manifest_hash"],
                expected_manifest_generated_at=manifest.get("generated_at"),
                expected_execution_id=f"gha-{request['run_id']}-{request['run_attempt']}",
                expected_adapter_kinds=accepted_kinds,
            )
            _require(summary_valid, "runner_summary_invalid")
            _require(_time(runner_summary["finished_at"]) < artifact_cutoff,
                     "runner_finished_after_artifact_creation")
            reported_configs = runner_summary.get("adapter_config_hashes", {})
        _require(expected_configs.keys() <= reported_configs.keys(), "adapter_config_digest_missing")
        _require(all(reported_configs[kind] == digest for kind, digest in expected_configs.items()),
                 "adapter_config_digest_mismatch")
        accepted = {f"evidence/{OUTPUT_FILES[kind]}" for kind in accepted_kinds}
        _require({name for name in paths if name.startswith("evidence/")} == accepted | {"evidence/intake-manifest.json"}, "unbound_envelope_present")
        # Optional delivery files are transported unchanged. Their signatures,
        # hashes, scope and version are verified by assembly/reconciliation.
        summary = {
            "reception_version": RECEIPT_VERSION, "status": "received", "release_authorized": False,
            "repository": repository, "workflow_id": workflow_id, "run_id": request["run_id"],
            "run_attempt": request["run_attempt"], "artifact_id": request["artifact_id"],
            "artifact_name": request["artifact_name"],
            "artifact_created_at": artifact_created_at.astimezone(timezone.utc).isoformat(),
            "archive_sha256": request["archive_sha256"], "commit_sha": commit_sha,
            "target": target, "tenant_id": tenant_id, "release_batch_id": release_batch_id,
            "execution_id": manifest["execution_id"],
            "max_age_hours": max_age_hours,
            "accepted_evidence_kinds": sorted(accepted_kinds),
            "runner_summary_status": "matched" if summary_path is not None else "not_provided",
            "adapter_config_hashes": reported_configs,
            "independently_matched_adapter_config_kinds": sorted(expected_configs),
            "intake_manifest_hash": manifest["manifest_hash"], "trust_directory_hash": directory["directory_hash"],
            "file_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()},
            "delivery_contracts_verified": False,
        }
        (stage / "reception-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # Never merge with an existing directory, including concurrent arrivals.
        _publish_directory_exclusive(stage, output_dir)
    return summary


_RECEPTION_ACTIONS = {
    "request_file_unavailable": "请从本次成功尝试下载并解压候选请求，直接指定解压出的普通 JSON 文件。",
    "request_too_large": "候选请求最多 4 KiB。请确认选中的是接收请求 JSON，而非 ZIP 或证据清单。",
    "request_json_invalid": "请提供解压后的 UTF-8 候选接收请求 JSON，或核对发布侧仓库变量中的 JSON。",
    "request_duplicate_fields": "候选请求有重复字段。请重新取回本次文件，不要合并或手工修补请求。",
    "request_fields_invalid": "请提交候选请求本身，不要使用工作流日志中的外层摘要、静态预检报告或证据清单。",
    "request_version_invalid": "请使用本次成功尝试生成的 customer-artifact-request-v1 请求。",
    "request_id_invalid": "请核对请求中的运行编号、尝试次数和正式证据工件 ID。",
    "request_reference_invalid": "请核对请求中的正式证据工件名与预先分配的发布批次。",
    "request_digest_invalid": "请使用本次正式证据工件的 64 位小写 SHA-256。",
    "release_batch_mismatch": "请求批次与接收参数不符。请核对批准的发布批次及本次请求，不要改写请求中的批次。",

    "run_not_successful": "请在 GitHub Actions 核对固定尝试是否已成功完成，再重试接收。",
    "workflow_not_trusted": "核对批准的来源工作流编号和接收请求。",
    "run_event_not_trusted": "来源运行须由获准工作流手动发起。请确认事件类型及对应尝试，使用该次成功运行的请求。",
    "run_repository_mismatch": "核对获准来源和发布工作流所属仓库。请选择同一仓库内的客户证据运行。",
    "run_commit_mismatch": "来源运行和本次发布的提交不同。请根据批准记录选择对应提交的正式工件；不要改写原请求或证据。",
    "artifact_run_mismatch": "该正式工件不属于请求指定的运行或提交。请重新下载同次成功尝试生成的候选接收请求。",
    "artifact_size_invalid": "请检查正式工件是否为空或超过 16 MiB。只按规定范围重新组包，不附原始日志或截图。",
    "github_http_error": "检查工件是否可见、是否仍在保留期内，以及接收凭据是否有 Actions 读取权限。",
    "github_transport_error": "检查受控 Runner 到 GitHub 和工件存储的网络连通性，然后重试接收同一个固定请求。",
    "github_response_incomplete": "工件传输不完整。检查受控网络后重新接收同一固定请求，并保留原失败记录。",
    "download_redirect_invalid": "工件下载地址未通过校验。请检查受控代理及 GitHub 工件服务；不要手工转发令牌。",
    "intake_missing": "正式 ZIP 缺少 evidence/intake-manifest.json。请由来源方按固定目录重新组包并提供新请求。",
    "runner_summary_invalid": "请让来源方核对本次执行摘要与摄取清单、范围及执行编号是否一致，不要更改原摘要。",
    "unbound_envelope_present": "正式 ZIP 中有未被本次清单接受的证据封套。请由来源方核对上传范围并生成新工件。",
    "run_identity_mismatch": "核对来源运行编号及尝试次数，使用对应尝试生成的接收请求。",
    "customer_evidence_artifact_name_invalid": "请使用本次实际验收摘要中的正式工件请求，并核对运行编号和尝试次数。静态预检工件仅供排障。",
    "artifact_identity_mismatch": "核对接收请求的工件 ID 和名称，使用同一成功尝试生成的候选请求。",
    "artifact_attempt_or_time_mismatch": "核对工件创建时间与来源工作流尝试，使用该次尝试生成的有效工件。",
    "artifact_expired": "从受控工作流取得仍在保留期内的新工件及配套接收请求。",
    "artifact_digest_mismatch": "核对该次来源运行记录的工件摘要和接收请求。",
    "archive_digest_mismatch": "核对下载工件与接收请求固定的归档摘要。",
    "trust_anchor_missing": "从独立批准渠道取得受信目录摘要。",
    "trust_directory_invalid": "核对审批记录中的受信目录及独立摘要。",
    "reception_max_age_invalid": "证据有效期须为 1 至 168 小时的整数。",
    "adapter_config_expectation_invalid": "独立批准的适配器配置摘要须为 64 位小写 SHA-256 十六进制值。",
    "adapter_config_digest_missing": "来源执行摘要缺少要求核对的配置摘要，请取得附有该摘要的本次执行工件。",
    "adapter_config_digest_mismatch": "来源执行摘要与独立批准值不一致，请核对批准记录和实际配置版本。",
    INTAKE_AFTER_ARTIFACT_CREATION: "摄取清单或签名封套的生成时间晚于工件创建。核对受控 Runner 时钟后重新采集、签名和上传，不修改原件。",
    "runner_finished_after_artifact_creation": "执行摘要的完成时间晚于工件创建。核对受控 Runner 时钟后重新执行并上传。",
    INTAKE_EVIDENCE_EXPIRED: "工件可下载，但摄取清单或证据封套已过期。请从受控环境重新取得并摄取有效证据，使用新的固定工件请求。",
    BACKUP_MIGRATION_MISMATCH: "请客户数据库负责人和发布负责人核对恢复库的实际迁移版本及本批批准的部署版本。请保留原件，按批准版本重新验收和摄取后交接新工件。",
    "intake_verification_failed": "在受控环境核对证据清单、执行范围及受信签名。",
    "output_already_exists": "保留已有目录，核对其接收记录后使用新的输出位置。",
}


_RUN_STATE_ACTIONS = {
    "pending": "来源尝试尚未结束。请等待同一次尝试成功完成，再重试接收。",
    "completed_without_success": "来源尝试已结束但未成功。请检查来源的失败步骤，处理后用成功尝试生成的新接收请求。",
    "unconfirmed": "无法确认来源尝试状态。请在 GitHub Actions 核对固定尝试的状态和结论，再决定如何交接。",
}


def source_run_state_action(state: str | None) -> str | None:
    return _RUN_STATE_ACTIONS.get(state or "")


def _append_step_summary(reason: str | None, *, reception: dict[str, Any] | None = None, run_state: str | None = None) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = ["## 客户证据接收", ""]
    if reason is None:
        lines.append("已通过固定来源、工件摘要及摄取证据签名核验，等待发布复核。")
        if reception is not None:
            lines.append(
                f"来源执行：`{reception['execution_id']}` · 工件：`{reception['artifact_name']}`"
                f"（ID `{reception['artifact_id']}`） · GitHub 创建时间：`{reception['artifact_created_at']}`。"
            )
            labels = {"oidc": "OIDC", "workspace": "同源工作区", "backup": "备份恢复"}
            kinds = reception["accepted_evidence_kinds"]
            lines.append("已摄取 " + "、".join(label for kind, label in labels.items() if kind in kinds) + "。")
            if reception["runner_summary_status"] == "matched":
                lines.append("执行摘要与本次摄取的材料范围及执行编号一致。")
            else:
                lines.append("工件未附执行摘要。如需核对适配器执行情况，请向客户交付方取得本次执行记录。")
            matched = set(reception["independently_matched_adapter_config_kinds"])
            for kind in ADAPTER_CONFIG_KINDS:
                if kind in reception["adapter_config_hashes"]:
                    status = "与独立批准值一致" if kind in matched else "仅来源报告，未与独立批准值核对"
                    lines.append(f"{labels[kind]}配置摘要：{status}。")
    else:
        lines.append("接收步骤已阻断，当前流程不能使用该次结果继续发布复核。")
        lines.append(source_run_state_action(run_state) or _RECEPTION_ACTIONS.get(reason, "请查看接收步骤日志中的固定诊断原因。"))
    try:
        with Path(path).open("a", encoding="utf-8") as summary:
            summary.write("\n".join(lines) + "\n")
    except OSError:
        pass  # The JSON result and workflow status remain authoritative.


def main() -> int:
    parser = argparse.ArgumentParser(description="按固定 GitHub 工件 ID/摘要接收客户证据，复核签名；不批准发布")
    parser.add_argument("--request-file", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--trust-directory", type=Path, required=True)
    parser.add_argument("--expected-trust-directory-hash", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--trusted-workflow-id", type=int, required=True)
    parser.add_argument("--expected-commit-sha", required=True)
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--target", choices=sorted(REQUIRED_BY_TARGET), required=True)
    parser.add_argument("--release-batch-id", required=True)
    parser.add_argument("--github-output", type=Path)
    for kind in ADAPTER_CONFIG_KINDS:
        parser.add_argument(f"--expected-{kind}-config-sha256",
                            default=os.getenv(f"CUSTOMER_EXPECTED_{kind.upper()}_CONFIG_SHA256") or None)
    parser.add_argument("--frozen-adapter-config-expectations")
    parser.add_argument("--max-age-hours", default=os.getenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS") or str(DEFAULT_DELIVERY_MAX_AGE_HOURS))
    args = parser.parse_args()
    try:
        _require(re.fullmatch(r"[0-9]{1,3}", args.max_age_hours), "reception_max_age_invalid")
        max_age_hours = int(args.max_age_hours)
        _require(valid_delivery_max_age(max_age_hours), "reception_max_age_invalid")
        if args.github_output:
            _require(args.output_dir.name == "_customer-evidence", "workflow_output_dir_invalid")
        request = load_request(args.request_file, os.environ.get("CUSTOMER_ARTIFACT_REQUEST", ""))
        # Artifact mode must not silently fall back to a checked-in customer file.
        legacy = json.loads(os.environ.get("CUSTOMER_ARTIFACT_LEGACY_INPUTS", "{}"))
        if isinstance(legacy, dict) and "release_options" in legacy:
            legacy = {**legacy, **load_release_options(legacy["release_options"])}
        _require(isinstance(legacy, dict) and not any(legacy.get(key) for key in CUSTOMER_EVIDENCE_FILE_OPTIONS), "mixed_customer_inputs")
        identity = {key: os.environ.get("DEPLOYMENT_EXPECTED_" + key.upper(), "") for key in ("image_digest", "commit_sha", "migration_head")}
        expected_configs = {
            kind: digest for kind in ADAPTER_CONFIG_KINDS
            if (digest := getattr(args, f"expected_{kind}_config_sha256")) is not None
        }
        if args.frozen_adapter_config_expectations is not None:
            _require(not expected_configs, "adapter_config_expectation_invalid")
            try:
                expected_configs = json.loads(args.frozen_adapter_config_expectations)
            except (ValueError, RecursionError):
                raise ReceptionError("adapter_config_expectation_invalid") from None
            _require(isinstance(expected_configs, dict), "adapter_config_expectation_invalid")
        summary = receive_customer_artifact(
            request, args.output_dir, repository=args.repository, workflow_id=args.trusted_workflow_id,
            commit_sha=args.expected_commit_sha, tenant_id=args.tenant_id, target=args.target,
            release_batch_id=args.release_batch_id, trust_directory_path=args.trust_directory,
            expected_trust_directory_hash=args.expected_trust_directory_hash,
            deployment_identity=identity if any(identity.values()) else None, token=os.environ.get("GH_TOKEN", ""),
            max_age_hours=max_age_hours,
            expected_adapter_config_hashes=expected_configs,
        )
        if args.github_output:
            # Workflow integration uses this one fixed, new repository-root path.
            outputs = {"customer_evidence_dir": "_customer-evidence/evidence", "customer_intake_manifest": "_customer-evidence/evidence/intake-manifest.json",
                       "customer_intake_manifest_hash": summary["intake_manifest_hash"],
                       "artifact_request": json.dumps(validate_request(request), separators=(",", ":")),
                       "trusted_workflow_id": str(args.trusted_workflow_id), "customer_execution_id": summary["execution_id"]}
            outputs.update({key: "_customer-evidence/" + name for key, name in OPTIONAL_FILES.items() if name in summary["file_sha256"]})
            outputs["adapter_config_expectations"] = json.dumps(expected_configs, separators=(",", ":"))
            with args.github_output.open("a", encoding="utf-8") as output:
                output.write("".join(f"{key}={value}\n" for key, value in outputs.items()))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        _append_step_summary(None, reception=summary)
        return 0
    except (ValueError, OSError, UnicodeDecodeError, RecursionError, TypeError, KeyError) as error:
        # Never print a remote body, signed URL, payload, private path or token.
        reason = str(error) if isinstance(error, ReceptionError) else "reception_input_or_io_invalid"
        result = {"reception_version": RECEIPT_VERSION, "status": "blocked", "release_authorized": False, "reason_code": reason}
        run_state = error.state if isinstance(error, RunNotSuccessful) else None
        if source_run_state_action(run_state) is not None:
            result["source_run_state"] = run_state
        print(json.dumps(result))
        _append_step_summary(reason, run_state=run_state)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
