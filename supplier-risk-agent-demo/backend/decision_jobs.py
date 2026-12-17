"""Auditable batch decision jobs, sandbox webhooks, and integration governance."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from collections import defaultdict, deque
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from backend.counterparty_repository import CounterpartyRepository
from backend.db_models import DecisionJobItemRecord, DecisionJobRecord, DecisionWebhookDeliveryRecord
from backend.decision_api import DecisionApiError, execute_decision
from backend.decision_input_snapshot import capture_decision_input, validate_input_snapshot, input_capture_summary
from backend.decision_job_ownership import ExecutionLease, ExecutionOwnershipLost, LEASE_SECONDS, database_now, guard_ownership, claim_expired_execution, utc
from backend.repository import AuditRepository, DemoRepository, ModelGovernanceRepository, content_hash
from backend.schemas import DecisionFieldMappingPreview, DecisionJobCreate
from backend.security import Principal
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from backend.tenant_registry import TenantRegistry


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, client_id: str, limit: int, now: float | None = None) -> None:
        current = monotonic() if now is None else now
        with self._lock:
            events = self._events[client_id]
            while events and current - events[0] >= 1:
                events.popleft()
            if len(events) >= limit:
                raise DecisionApiError(
                    "RATE_LIMIT_EXCEEDED", "客户端 QPS 已达到接入配额", 429,
                    {"limit_type": "qps", "limit": limit, "retry_after_seconds": 1},
                )
            events.append(current)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


job_rate_limiter = SlidingWindowLimiter()


def client_profile(principal: Principal, session: Session) -> dict:
    profile = TenantRegistry(session).client_profile(principal.tenant_id, principal.client_id)
    profile.update(
        {
            "environment": "sandbox",
            "production_secret_exposed": False,
            "authentication": "Bearer token (development identity only)",
            "signature_algorithm": "HMAC-SHA256",
            "signature_input": "timestamp.canonical_json_body",
            "signature_headers": ["X-Hengxin-Webhook-Id", "X-Hengxin-Timestamp", "X-Hengxin-Signature"],
        }
    )
    return profile


class DecisionJobRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def create(self, request: DecisionJobCreate, principal: Principal, demo_repository: DemoRepository) -> tuple[dict, bool]:
        profile = client_profile(principal, self.session)
        job_rate_limiter.check(f"{profile['tenant_id']}:{profile['client_id']}", profile["qps_limit"])
        canonical = request.model_dump(mode="json", exclude_none=False)
        request_hash = content_hash(canonical)
        existing = self.session.scalars(
            select(DecisionJobRecord).where(
                DecisionJobRecord.tenant_id == profile["tenant_id"],
                DecisionJobRecord.job_key == request.job_key,
            )
        ).first()
        if existing:
            if existing.request_hash != request_hash:
                raise DecisionApiError(
                    "IDEMPOTENCY_CONFLICT", "job_key 已被不同批次请求占用", 409,
                    {"job_key": request.job_key, "original_request_hash": existing.request_hash, "incoming_request_hash": request_hash},
                )
            return serialize_job(existing, idempotent=True), True

        self._check_capacity(profile, len(request.requests))
        resolver = TenantRuntimeAssetResolver(TenantAssetRepository(self.session), demo_repository)
        frozen_items = []
        try:
            for item in request.requests:
                selection = item.assets
                frozen_items.append({
                    "request_id": item.request_id,
                    "input_snapshot": capture_decision_input(item, self.session, CounterpartyRepository(self.session), principal),
                    "assets": resolver.resolve_routed_graph(
                        principal.tenant_id, selection.model_key,
                        item.counterparty_id or str((item.input or {}).get("id") or item.request_id),
                        "decision_job", f"{request.job_key}:{item.request_id}",
                        model_version=selection.model_version,
                        pipeline_code=selection.pipeline_code,
                        pipeline_version=selection.pipeline_version,
                        rule_set_versions=selection.rule_set_versions,
                        rule_versions=selection.rule_versions,
                    ),
                })
        except TenantAssetError as exc:
            raise DecisionApiError(exc.code, exc.message, exc.status_code, exc.details) from exc
        asset_snapshot = {
            "schema_version": "tenant-runtime-assets-v1",
            "capture_status": "frozen_at_queue",
            "input_capture_version": "decision-job-input-snapshot-v1",
            "items": frozen_items,
        }
        asset_snapshot["resolution_hash"] = content_hash([
            {"request_id": item["request_id"], "resolution_hash": item["assets"]["resolution_hash"]}
            for item in frozen_items
        ])
        assets_hash = content_hash(asset_snapshot)
        callback = deepcopy(canonical["callback"])
        callback.pop("simulate_status_sequence", None)
        callback["simulation_plan_hash"] = content_hash(request.callback.simulate_status_sequence)
        record = DecisionJobRecord(
            id=str(uuid4()), job_key=request.job_key, request_hash=request_hash,
            tenant_id=profile["tenant_id"], client_id=profile["client_id"], status="queued",
            total_count=len(request.requests), succeeded_count=0, failed_count=0,
            request_json=canonical, results_json=[], failures_json=[], callback_json=callback,
            asset_snapshot_json=asset_snapshot, assets_hash=assets_hash,
            created_by=principal.subject, created_by_name=principal.name,
        )
        self.session.add(record)
        try:
            self.session.flush()
            self._create_item_journal(record)
            self.audit.append(
                "decision_job", record.id, "decision_job_queued", principal.subject,
                {"job_key": record.job_key, "tenant_id": record.tenant_id, "total_count": record.total_count, "request_hash": record.request_hash, "assets_hash": assets_hash, "asset_resolution_hash": asset_snapshot["resolution_hash"], "input_snapshot_hashes": [item["input_snapshot"]["snapshot_hash"] for item in frozen_items]},
            )
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            existing = self.session.scalars(
                select(DecisionJobRecord).where(
                    DecisionJobRecord.tenant_id == profile["tenant_id"],
                    DecisionJobRecord.job_key == request.job_key,
                )
            ).first()
            if existing and existing.request_hash == request_hash:
                return serialize_job(existing, idempotent=True), True
            if existing:
                raise DecisionApiError(
                    "IDEMPOTENCY_CONFLICT", "job_key 已被不同批次请求占用", 409,
                    {"job_key": request.job_key, "original_request_hash": existing.request_hash, "incoming_request_hash": request_hash},
                )
            raise
        self.session.refresh(record)
        return serialize_job(record), False

    def _create_item_journal(self, job: DecisionJobRecord) -> None:
        frozen = {item["request_id"]: item["assets"] for item in job.asset_snapshot_json["items"]}
        for index, request in enumerate(job.request_json["requests"]):
            self.session.add(DecisionJobItemRecord(
                job_id=job.id, item_index=index, tenant_id=job.tenant_id,
                request_id=request["request_id"], request_hash=content_hash(request),
                assets_hash=content_hash(frozen[request["request_id"]]), status="pending",
                result_json={}, failure_json={},
            ))
        self.session.flush()

    def progress(self, job_id: str, principal: Principal) -> dict:
        job = self.get(job_id, principal)
        rows = self.session.scalars(select(DecisionJobItemRecord).where(
            DecisionJobItemRecord.job_id == job.id,
            DecisionJobItemRecord.tenant_id == job.tenant_id,
        ).order_by(DecisionJobItemRecord.item_index)).all()
        if rows:
            self._verify_item_journal(job, rows)
        return {
            "schema_version": "decision-job-progress-v1", "read_only": True,
            "job_id": job.id, "job_status": job.status, "journal_available": bool(rows),
            "total_count": job.total_count,
            "settled_count": sum(row.status != "pending" for row in rows),
            "items": [{**serialize_job_item(row), "input_capture": input_capture_summary(next(
                (item.get("input_snapshot") for item in job.asset_snapshot_json.get("items", []) if item["request_id"] == row.request_id), None))} for row in rows],
            "limitations": ["条目日志不是批量完成证据；普通run拒绝running，受控恢复需另行检查权限与过期租约",
                            "新任务固定排队输入及质量证据，策略变化仍会阻断；历史无输入快照不能声称可复现",
                            "历史任务无日志时不补造条目结果"],
        }

    def _verify_item_journal(self, job: DecisionJobRecord, rows: list[DecisionJobItemRecord]) -> None:
        try:
            self._check_item_journal(job, rows)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
            raise DecisionApiError("DECISION_JOB_JOURNAL_INTEGRITY_FAILED", "批量条目日志结构异常，请保留原任务并核对", 409, {"job_id": job.id}) from exc

    def _check_item_journal(self, job: DecisionJobRecord, rows: list[DecisionJobItemRecord]) -> None:
        requests = job.request_json["requests"]
        frozen = {item["request_id"]: item["assets"] for item in job.asset_snapshot_json["items"]}
        captured = {item["request_id"]: item.get("input_snapshot") for item in job.asset_snapshot_json["items"]}
        valid = content_hash(job.request_json) == job.request_hash and content_hash(job.asset_snapshot_json) == job.assets_hash
        valid = valid and len(rows) == job.total_count == len(requests)
        parsed = DecisionJobCreate.model_validate(job.request_json).requests if job.asset_snapshot_json.get("input_capture_version") else None
        for index, row in enumerate(rows):
            if not valid:
                break
            request = requests[index]
            if job.asset_snapshot_json.get("input_capture_version"):
                validate_input_snapshot(captured.get(row.request_id), parsed[index], job.tenant_id)
            valid = (row.item_index == index and row.tenant_id == job.tenant_id
                     and row.request_id == request["request_id"] and row.request_hash == content_hash(request)
                     and row.assets_hash == content_hash(frozen.get(row.request_id)))
            if row.status == "pending":
                valid = valid and row.execution_generation == 0 and not row.result_json and not row.failure_json and row.outcome_hash is None and row.completed_at is None
            else:
                valid = valid and row.status in {"succeeded", "failed"}
                valid = valid and (row.execution_generation == 0 if job.execution_generation == 0
                                   else 1 <= row.execution_generation <= job.execution_generation)
                valid = valid and row.completed_at is not None and row.outcome_hash == content_hash(job_item_outcome(row))
                outcome = row.result_json if row.status == "succeeded" else row.failure_json
                valid = valid and outcome.get("index") == index and outcome.get("request_id") == row.request_id
                valid = valid and bool(row.result_json) == (row.status == "succeeded") and bool(row.failure_json) == (row.status == "failed")
        if valid and job.status in {"completed", "completed_with_errors", "failed"}:
            results = [row.result_json for row in rows if row.status == "succeeded"]
            failures = [row.failure_json for row in rows if row.status == "failed"]
            valid = (all(row.status != "pending" for row in rows)
                     and results == job.results_json and failures == job.failures_json
                     and len(results) == job.succeeded_count and len(failures) == job.failed_count)
        if not valid:
            raise DecisionApiError("DECISION_JOB_JOURNAL_INTEGRITY_FAILED", "批量条目日志与原任务不一致，请保留原任务并核对", 409, {"job_id": job.id})

    def _settle_item(self, job_id: str, index: int, result: dict | None, failure: dict | None, *, lease: ExecutionLease) -> None:
        guard_ownership(self.session, lease)
        row = self.session.get(DecisionJobItemRecord, (job_id, index))
        if row is None or row.status != "pending":
            raise DecisionApiError("DECISION_JOB_ITEM_STATE_CONFLICT", "批量条目状态已变化，不能覆盖原记录", 409)
        row.execution_generation = lease.generation
        row.status = "succeeded" if result is not None else "failed"
        row.result_json, row.failure_json = result or {}, failure or {}
        row.completed_at = datetime.now(timezone.utc)
        row.outcome_hash = content_hash(job_item_outcome(row))
        # The decision and its journal outcome share this commit. Do not put
        # journal persistence inside the execution-error catch/retry path.
        guard_ownership(self.session, lease, renew=True)
        self.session.commit()

    def _check_capacity(self, profile: dict, requested_count: int) -> None:
        running = self.session.scalar(
            select(func.count(DecisionJobRecord.id)).where(
                DecisionJobRecord.tenant_id == profile["tenant_id"], DecisionJobRecord.status == "running"
            )
        ) or 0
        if running >= profile["concurrent_job_limit"]:
            raise DecisionApiError(
                "RATE_LIMIT_EXCEEDED", "并行批量任务数已达到接入配额", 429,
                {"limit_type": "concurrent_jobs", "limit": profile["concurrent_job_limit"], "retry_after_seconds": 5},
            )
        # UTC bounds avoid session-timezone date casts and work on both databases.
        day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        used = self.session.scalar(
            select(func.coalesce(func.sum(DecisionJobRecord.total_count), 0)).where(
                DecisionJobRecord.tenant_id == profile["tenant_id"],
                DecisionJobRecord.created_at >= day_start,
                DecisionJobRecord.created_at < day_end,
            )
        ) or 0
        if used + requested_count > profile["daily_item_quota"]:
            raise DecisionApiError(
                "RATE_LIMIT_EXCEEDED", "当日决策笔数将超过接入配额", 429,
                {"limit_type": "daily_items", "limit": profile["daily_item_quota"], "used": int(used), "requested": requested_count, "retry_after_seconds": 3600},
            )

    def get(self, job_id: str, principal: Principal) -> DecisionJobRecord:
        record = self.session.get(DecisionJobRecord, job_id)
        if record is None:
            raise DecisionApiError("DECISION_JOB_NOT_FOUND", "批量决策任务不存在", 404, {"job_id": job_id})
        if not _can_access_tenant(principal, record.tenant_id):
            raise DecisionApiError("DECISION_JOB_NOT_FOUND", "批量决策任务不存在", 404, {"job_id": job_id})
        return record

    def list(self, principal: Principal, limit: int = 50) -> list[dict]:
        statement = (
            select(DecisionJobRecord)
            .where(DecisionJobRecord.tenant_id == principal.tenant_id)
            .order_by(DecisionJobRecord.created_at.desc())
            .limit(limit)
        )
        return [serialize_job(row) for row in self.session.scalars(statement).all()]

    def run(
        self,
        job_id: str,
        principal: Principal,
        demo_repository: DemoRepository,
        counterparty_repository: CounterpartyRepository,
        governance: ModelGovernanceRepository,
    ) -> dict:
        record = self.get(job_id, principal)
        if record.status in {"completed", "completed_with_errors", "failed"}:
            return serialize_job(record, idempotent=True)
        if record.status == "running":
            raise DecisionApiError("DECISION_JOB_ALREADY_RUNNING", "批量任务正在执行", 409, {"job_id": job_id})
        if content_hash(record.asset_snapshot_json) != record.assets_hash:
            raise DecisionApiError("ASSET_INTEGRITY_FAILED", "批量任务冻结资产快照哈希不一致", 409, {"job_id": record.id})

        if record.asset_snapshot_json.get("input_capture_version") != "decision-job-input-snapshot-v1":
            raise DecisionApiError("DECISION_JOB_INPUT_SNAPSHOT_MISSING", "原待执行任务没有排队输入快照，请保留原记录并明确创建新的任务", 409, {"job_id": job_id})
        rows = self.session.scalars(select(DecisionJobItemRecord).where(
            DecisionJobItemRecord.job_id == record.id,
        ).order_by(DecisionJobItemRecord.item_index)).all()
        if not rows:  # legacy queued jobs only; terminal/running returned above
            self._create_item_journal(record)
            rows = self.session.scalars(select(DecisionJobItemRecord).where(
                DecisionJobItemRecord.job_id == record.id,
            ).order_by(DecisionJobItemRecord.item_index)).all()
        self._verify_item_journal(record, rows)
        if any(row.status != "pending" for row in rows):
            raise DecisionApiError("DECISION_JOB_ITEM_STATE_CONFLICT", "待执行任务已有条目结果，不能重新执行", 409)
        # Read before dirtying the optimistic claim: clock queries can autoflush.
        # Stale writes must be handled inside the try below.
        claim_expires_at = database_now(self.session) + timedelta(seconds=LEASE_SECONDS)
        record.status = "running"
        record.started_at = datetime.now(timezone.utc)
        record.execution_generation += 1
        record.execution_token = str(uuid4())
        record.execution_owner = principal.subject
        record.execution_lease_expires_at = claim_expires_at
        lease = ExecutionLease(job_id, principal.tenant_id, record.execution_token, record.execution_generation)
        try:
            # Win the versioned job update before extending its audit chain.
            # Both writes still commit together, but a loser cannot race an
            # audit insertion against the winning claim's previous_hash.
            self.session.flush()
            self.audit.append("decision_job", job_id, "decision_job_execution_claimed", principal.subject,
                              {"execution_generation": lease.generation})
            self.session.commit()
        except StaleDataError as exc:
            self.session.rollback()
            raise DecisionApiError(
                "DECISION_JOB_STATE_CONFLICT", "批量任务已被其他请求更新，请只读查询原任务后再决定下一步", 409,
                {"job_id": job_id},
            ) from exc
        return self._execute_claimed(record, lease, principal, demo_repository, counterparty_repository, governance)

    def _validate_recovery_inputs(self, record, rows, principal):
        from backend.decision_api import _resolve_input_quality_policy
        requests = DecisionJobCreate.model_validate(record.request_json).requests
        captures = {item["request_id"]: item["input_snapshot"] for item in record.asset_snapshot_json["items"]}
        for row in rows:
            if row.status != "pending":
                continue
            request = requests[row.item_index]
            snapshot = validate_input_snapshot(captures[row.request_id], request, record.tenant_id)
            if snapshot["mode"] == "ready" and _resolve_input_quality_policy(request, self.session, principal) != snapshot["enforcement_policy"]:
                raise DecisionApiError("DECISION_JOB_INPUT_POLICY_CHANGED", "排队后输入质量策略已变化，请保留原任务并按当前策略重新准备", 409)

    def recovery_readiness(self, job_id, principal):
        record = self.get(job_id, principal)
        if record.tenant_id != principal.tenant_id:
            raise DecisionApiError("DECISION_JOB_NOT_FOUND", "批量决策任务不存在", 404)
        now = database_now(self.session)
        blockers = []
        if record.status != "running":
            blockers.append("DECISION_JOB_NOT_RUNNING")
        if not record.execution_token or record.execution_generation < 1 or record.execution_lease_expires_at is None:
            blockers.append("DECISION_JOB_OWNERSHIP_HISTORY_MISSING")
        elif utc(record.execution_lease_expires_at) > now:
            blockers.append("DECISION_JOB_LEASE_ACTIVE")
        if record.asset_snapshot_json.get("input_capture_version") != "decision-job-input-snapshot-v1":
            blockers.append("DECISION_JOB_INPUT_SNAPSHOT_MISSING")
        rows = self.session.scalars(select(DecisionJobItemRecord).where(DecisionJobItemRecord.job_id == job_id).order_by(DecisionJobItemRecord.item_index)).all()
        if not rows:
            blockers.append("DECISION_JOB_JOURNAL_MISSING")
        elif "DECISION_JOB_INPUT_SNAPSHOT_MISSING" not in blockers:
            self._verify_item_journal(record, rows)
            try:
                self._validate_recovery_inputs(record, rows, principal)
            except DecisionApiError as exc:
                blockers.append(exc.code)
        return {"schema_version": "decision-job-recovery-readiness-v1", "read_only": True,
                "job_id": job_id, "execution_generation": record.execution_generation,
                "lease_expires_at": utc(record.execution_lease_expires_at).isoformat() if record.execution_lease_expires_at else None,
                "observed_at": now.isoformat(), "pending_count": sum(row.status == "pending" for row in rows),
                "settled_count": sum(row.status != "pending" for row in rows),
                "eligible": not blockers, "can_recover": principal.can("decision_api:recover") and principal.can("decision_api:execute"),
                "blockers": blockers, "limitations": ["只读检查不领取任务；恢复时重新检查并竞争任务锁", "恢复只执行未结算条目，原成功和失败均保留", "沙箱回调仅为模拟投递"]}

    def recover(self, job_id, payload, principal, demo_repository, counterparty_repository, governance):
        if not principal.can("decision_api:recover") or not principal.can("decision_api:execute"):
            raise DecisionApiError("DECISION_JOB_RECOVERY_FORBIDDEN", "当前身份没有批量恢复权限", 403)
        lease = claim_expired_execution(self.session, job_id, principal,
                                       expected_generation=payload.expected_generation, reason=payload.reason)
        record = self.session.get(DecisionJobRecord, job_id, populate_existing=True)
        return self._execute_claimed(record, lease, principal, demo_repository, counterparty_repository, governance)

    def _execute_claimed(self, record, lease, principal, demo_repository, counterparty_repository, governance):
        job_id = record.id
        results: list[dict] = []
        failures: list[dict] = []
        requests = DecisionJobCreate.model_validate(record.request_json).requests
        frozen_by_request = {
            item["request_id"]: item["assets"]
            for item in record.asset_snapshot_json.get("items", [])
        }
        input_by_request = {item["request_id"]: item["input_snapshot"] for item in record.asset_snapshot_json["items"]}
        for index, request in enumerate(requests):
            guard_ownership(self.session, lease)
            item = self.session.get(DecisionJobItemRecord, (job_id, index), populate_existing=True)
            if item.status != "pending":
                # Retain original result, failure, generation and outcome hash.
                continue
            result, failure = None, None
            try:
                frozen_assets = frozen_by_request.get(request.request_id)
                if frozen_assets is None:
                    raise DecisionApiError("ASSET_SNAPSHOT_MISSING", "批量任务缺少请求对应的冻结资产快照", 409, {"request_id": request.request_id})
                response, item_idempotent = execute_decision(
                    request, self.session, demo_repository, counterparty_repository, governance, principal,
                    frozen_assets=frozen_assets, frozen_input=input_by_request[request.request_id], commit=False,
                )
                result = {
                    "index": index, "request_id": request.request_id, "counterparty_id": response["counterparty_id"],
                    "rating": response["decision"].get("rating"), "final_admission": response["decision"].get("final_admission"),
                    "total_score": response["decision"].get("total_score"), "trace_id": response["trace_id"],
                    "evidence_hash": response["evidence"]["evidence_hash"], "idempotent": item_idempotent,
                }
            except DecisionApiError as exc:
                if isinstance(exc, ExecutionOwnershipLost):
                    raise
                if not exc.preserve_transaction:
                    self.session.rollback()
                failure = {"index": index, "request_id": request.request_id, "code": exc.code, "message": exc.message, "details": exc.details}
            except Exception:
                self.session.rollback()
                failure = {"index": index, "request_id": request.request_id, "code": "DECISION_EXECUTION_FAILED", "message": "决策执行发生未预期错误", "details": {}}
            self._settle_item(job_id, index, result, failure, lease=lease)

        guard_ownership(self.session, lease)
        settled = self.session.scalars(select(DecisionJobItemRecord).where(
            DecisionJobItemRecord.job_id == job_id,
        ).order_by(DecisionJobItemRecord.item_index)).all()
        self._verify_item_journal(record, settled)
        if any(row.status == "pending" for row in settled):
            raise DecisionApiError("DECISION_JOB_ITEMS_NOT_SETTLED", "批量任务仍有未结算条目", 409)
        results = [deepcopy(row.result_json) for row in settled if row.status == "succeeded"]
        failures = [deepcopy(row.failure_json) for row in settled if row.status == "failed"]

        record = self.session.get(DecisionJobRecord, job_id, populate_existing=True)
        completed_at = datetime.now(timezone.utc)
        record.results_json = results
        record.failures_json = failures
        record.succeeded_count = len(results)
        record.failed_count = len(failures)
        record.status = "completed" if not failures else "completed_with_errors" if results else "failed"
        record.completed_at = completed_at
        record.result_hash = content_hash({"results": results, "failures": failures})
        record.evidence_hash = content_hash(
            {"job_id": record.id, "request_hash": record.request_hash, "assets_hash": record.assets_hash, "result_hash": record.result_hash, "completed_at": completed_at.isoformat()}
        )
        self.audit.append(
            "decision_job", record.id, "decision_job_completed", principal.subject,
            {"status": record.status, "succeeded_count": len(results), "failed_count": len(failures), "assets_hash": record.assets_hash, "asset_resolution_hash": record.asset_snapshot_json.get("resolution_hash"), "result_hash": record.result_hash, "evidence_hash": record.evidence_hash},
        )
        # Sandbox delivery only records a simulated attempt; it performs no
        # external I/O. Persist it with completion so neither evidence can be
        # committed alone if the process exits between these operations.
        if record.request_json.get("callback", {}).get("mode") == "sandbox":
            self._create_and_attempt_webhook(record, principal)
        guard_ownership(self.session, lease, completing=True)
        self.session.commit()
        self.session.refresh(record)
        return serialize_job(record)

    def _create_and_attempt_webhook(self, job: DecisionJobRecord, principal: Principal) -> None:
        callback = job.request_json["callback"]
        payload = {
            "event": "decision.job.completed", "job_id": job.id, "job_key": job.job_key,
            "tenant_id": job.tenant_id, "client_id": job.client_id,
            "status": job.status, "total_count": job.total_count, "succeeded_count": job.succeeded_count,
            "failed_count": job.failed_count, "result_hash": job.result_hash, "evidence_hash": job.evidence_hash,
        }
        timestamp = str(int(datetime.now(timezone.utc).timestamp()))
        delivery = DecisionWebhookDeliveryRecord(
            id=str(uuid4()), job_id=job.id, event_type="decision.job.completed",
            endpoint_url=callback["endpoint_url"], secret_reference=callback["secret_reference"],
            payload_json=payload, payload_hash=content_hash(payload), signature_timestamp=timestamp,
            signature=sign_webhook(timestamp, payload, callback["secret_reference"]),
            attempt_count=0, max_attempts=callback["max_attempts"], status="pending",
            delivery_history_json=[], manual_redelivery_count=0,
        )
        self.session.add(delivery)
        self.session.flush()
        self._attempt_delivery(delivery, callback.get("simulate_status_sequence", [200]), principal, manual=False, commit=False)

    def retry_webhook(self, delivery_id: str, principal: Principal, redeliver: bool = False) -> dict:
        delivery = self.session.get(DecisionWebhookDeliveryRecord, delivery_id)
        if delivery is None:
            raise DecisionApiError("WEBHOOK_DELIVERY_NOT_FOUND", "Webhook 投递记录不存在", 404, {"delivery_id": delivery_id})
        job = self.get(delivery.job_id, principal)
        if redeliver:
            if delivery.status != "dead_letter":
                raise DecisionApiError("WEBHOOK_REDELIVERY_NOT_ALLOWED", "只有死信记录可以人工补发", 409, {"status": delivery.status})
            delivery.manual_redelivery_count += 1
            delivery.attempt_count = 0
            delivery.status = "pending"
            delivery.next_attempt_at = None
        elif delivery.status != "retry_scheduled":
            raise DecisionApiError("WEBHOOK_RETRY_NOT_ALLOWED", "当前投递状态不允许重试", 409, {"status": delivery.status})
        callback = job.request_json.get("callback", {})
        self._attempt_delivery(delivery, callback.get("simulate_status_sequence", [200]), principal, manual=redeliver)
        return serialize_webhook(delivery)

    def _attempt_delivery(self, delivery: DecisionWebhookDeliveryRecord, sequence: list[int], principal: Principal, manual: bool, *, commit: bool = True) -> None:
        now = datetime.now(timezone.utc)
        history = list(delivery.delivery_history_json or [])
        status_code = sequence[min(len(history), len(sequence) - 1)]
        delivery.attempt_count += 1
        delivered = 200 <= status_code < 300
        history.append(
            {
                "attempt": delivery.attempt_count, "attempted_at": now.isoformat(), "status_code": status_code,
                "outcome": "delivered" if delivered else "failed", "manual": manual,
            }
        )
        delivery.delivery_history_json = history
        delivery.last_status_code = status_code
        delivery.last_error = None if delivered else f"沙箱端点返回 HTTP {status_code}"
        if delivered:
            delivery.status = "delivered"
            delivery.delivered_at = now
            delivery.next_attempt_at = None
        elif delivery.attempt_count >= delivery.max_attempts:
            delivery.status = "dead_letter"
            delivery.next_attempt_at = None
        else:
            delivery.status = "retry_scheduled"
            delivery.next_attempt_at = now + timedelta(seconds=30 * (2 ** (delivery.attempt_count - 1)))
        self.audit.append(
            "decision_webhook", delivery.id, "decision_webhook_attempted", principal.subject,
            {"job_id": delivery.job_id, "attempt_count": delivery.attempt_count, "status": delivery.status, "status_code": status_code, "payload_hash": delivery.payload_hash, "signature": delivery.signature},
        )
        if commit:
            self.session.commit()
            self.session.refresh(delivery)

    def list_webhooks(self, job_id: str, principal: Principal) -> list[dict]:
        self.get(job_id, principal)
        rows = self.session.scalars(
            select(DecisionWebhookDeliveryRecord).where(DecisionWebhookDeliveryRecord.job_id == job_id).order_by(DecisionWebhookDeliveryRecord.created_at)
        ).all()
        return [serialize_webhook(row) for row in rows]


def job_item_outcome(row: DecisionJobItemRecord) -> dict:
    completed = row.completed_at
    if completed is not None:
        completed = completed.replace(tzinfo=timezone.utc) if completed.tzinfo is None else completed.astimezone(timezone.utc)
    outcome = {
        "job_id": row.job_id, "item_index": row.item_index, "tenant_id": row.tenant_id,
        "request_id": row.request_id, "request_hash": row.request_hash, "assets_hash": row.assets_hash,
        "status": row.status, "result": row.result_json, "failure": row.failure_json,
        "completed_at": completed.isoformat() if completed else None,
    }
    if row.execution_generation:
        outcome["execution_generation"] = row.execution_generation
    return outcome


def serialize_job_item(row: DecisionJobItemRecord) -> dict:
    return {**job_item_outcome(row), "outcome_hash": row.outcome_hash}


def sign_webhook(timestamp: str, payload: dict, secret_reference: str) -> str:
    secret = os.getenv("DECISION_WEBHOOK_SECRET", "sandbox-integration-secret")
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    message = f"{timestamp}.{canonical}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def serialize_job(record: DecisionJobRecord, idempotent: bool = False) -> dict:
    return {
        "id": record.id, "job_key": record.job_key, "tenant_id": record.tenant_id, "client_id": record.client_id,
        "status": record.status, "total_count": record.total_count, "succeeded_count": record.succeeded_count,
        "failed_count": record.failed_count, "results": deepcopy(record.results_json or []),
        "failures": deepcopy(record.failures_json or []), "callback": deepcopy(record.callback_json or {}),
        "asset_resolution": {
            "schema_version": record.asset_snapshot_json.get("schema_version"),
            "capture_status": record.asset_snapshot_json.get("capture_status"),
            "item_count": len(record.asset_snapshot_json.get("items", [])),
            "resolution_hash": record.asset_snapshot_json.get("resolution_hash"),
        },
        "evidence": {"request_hash": record.request_hash, "assets_hash": record.assets_hash, "result_hash": record.result_hash, "evidence_hash": record.evidence_hash},
        "idempotent": idempotent, "started_at": _iso(record.started_at), "completed_at": _iso(record.completed_at),
        "created_by": record.created_by, "created_by_name": record.created_by_name,
        "row_version": record.row_version, "created_at": _iso(record.created_at),
    }


def serialize_webhook(record: DecisionWebhookDeliveryRecord) -> dict:
    return {
        "id": record.id, "job_id": record.job_id, "event_type": record.event_type,
        "endpoint_url": record.endpoint_url, "secret_reference": record.secret_reference,
        "payload": deepcopy(record.payload_json), "payload_hash": record.payload_hash,
        "signature_timestamp": record.signature_timestamp, "signature": record.signature,
        "signature_headers": {
            "X-Hengxin-Webhook-Id": record.id,
            "X-Hengxin-Timestamp": record.signature_timestamp,
            "X-Hengxin-Signature": f"sha256={record.signature}",
        },
        "attempt_count": record.attempt_count, "max_attempts": record.max_attempts,
        "status": record.status, "last_status_code": record.last_status_code, "last_error": record.last_error,
        "next_attempt_at": _iso(record.next_attempt_at), "history": deepcopy(record.delivery_history_json or []),
        "manual_redelivery_count": record.manual_redelivery_count, "delivered_at": _iso(record.delivered_at),
        "created_at": _iso(record.created_at), "updated_at": _iso(record.updated_at),
    }


def preview_field_mapping(request: DecisionFieldMappingPreview) -> dict:
    normalized: dict = {}
    transformations: list[dict] = []
    errors: list[dict] = []
    required_targets = {"id", "name", "counterparty_type"}
    required_targets.update(item.target_path for item in request.mappings if item.required)
    mapped_targets: set[str] = set()
    for item in request.mappings:
        value, found = _read_path(request.source, item.source_field)
        operation: list[str] = []
        if not found or value is None or value == "":
            if item.default_value is None:
                if item.required or item.target_path in required_targets:
                    errors.append({"source_field": item.source_field, "target_path": item.target_path, "code": "REQUIRED_SOURCE_MISSING", "message": "必填源字段缺失且未配置默认值"})
                continue
            value = deepcopy(item.default_value)
            operation.append("default")
        if item.enum_mapping:
            key = str(value)
            if key not in item.enum_mapping:
                errors.append({"source_field": item.source_field, "target_path": item.target_path, "code": "ENUM_VALUE_UNMAPPED", "message": f"枚举值 {key} 未配置映射"})
                continue
            value = item.enum_mapping[key]
            operation.append("enum")
        if item.multiplier != 1:
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                errors.append({"source_field": item.source_field, "target_path": item.target_path, "code": "NUMERIC_CONVERSION_FAILED", "message": "倍率换算仅支持数值"})
                continue
            value *= item.multiplier
            operation.append(f"multiply:{item.multiplier:g}")
        _write_path(normalized, item.target_path, value)
        mapped_targets.add(item.target_path)
        transformations.append(
            {"source_field": item.source_field, "target_path": item.target_path, "operations": operation or ["copy"], "output_value": value}
        )
    missing_required = sorted(required_targets - mapped_targets)
    for target in missing_required:
        if not any(error["target_path"] == target for error in errors):
            errors.append({"source_field": None, "target_path": target, "code": "REQUIRED_TARGET_MISSING", "message": "必填目标字段未完成映射"})
    required_count = len(required_targets)
    covered = required_count - len(missing_required)
    return {
        "status": "ready" if not errors else "blocked",
        "normalized_input": normalized,
        "coverage": {"required_count": required_count, "mapped_required_count": covered, "coverage_rate": round(covered / required_count, 4) if required_count else 1},
        "missing_required": missing_required, "transformations": transformations, "errors": errors,
        "preview_hash": content_hash({"normalized_input": normalized, "transformations": transformations, "errors": errors}),
    }


def _read_path(source: dict, path: str) -> tuple[object, bool]:
    value: object = source
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None, False
        value = value[part]
    return value, True


def _write_path(target: dict, path: str, value: object) -> None:
    parts = path.split(".")
    current = target
    for part in parts[:-1]:
        current = current.setdefault(part, {})
    current[parts[-1]] = value


def _can_access_tenant(principal: Principal, tenant_id: str) -> bool:
    return principal.tenant_id == tenant_id


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
