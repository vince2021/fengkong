"""Database ownership guards and claim primitive for controlled batch recovery."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from backend.db_models import DecisionJobRecord, DecisionJobItemRecord
from backend.decision_api import DecisionApiError
from backend.repository import AuditRepository

LEASE_SECONDS = 300
TERMINAL = {"completed", "completed_with_errors", "failed"}


@dataclass(frozen=True)
class ExecutionLease:
    job_id: str
    tenant_id: str
    token: str
    generation: int


class ExecutionOwnershipLost(DecisionApiError):
    def __init__(self, job_id):
        super().__init__("DECISION_JOB_OWNERSHIP_LOST", "批量执行所有权已失效，请只读查询原任务，不要重新执行", 409, {"job_id": job_id})


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def database_now(session):
    if session.bind.dialect.name == "postgresql":
        return utc(session.scalar(select(func.clock_timestamp())))
    value = session.scalar(select(func.strftime("%Y-%m-%dT%H:%M:%f+00:00", "now")))
    return datetime.fromisoformat(value)


def sqlite_write_lock(session):
    if session.bind.dialect.name == "sqlite":
        connection = session.connection()
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")


def guard_ownership(session, lease, *, completing=False, renew=False):
    # Raw columns bypass a possibly stale ORM identity-map entry. The row lock
    # lives in the same transaction as decision, routing, item and audit writes.
    sqlite_write_lock(session)
    row = session.execute(select(
        DecisionJobRecord.status, DecisionJobRecord.execution_token,
        DecisionJobRecord.execution_generation, DecisionJobRecord.execution_lease_expires_at,
    ).where(DecisionJobRecord.id == lease.job_id, DecisionJobRecord.tenant_id == lease.tenant_id).with_for_update()).first()
    now = database_now(session)
    allowed = {"running", *TERMINAL} if completing else {"running"}
    if (row is None or row.status not in allowed or row.execution_token != lease.token
            or row.execution_generation != lease.generation or row.execution_lease_expires_at is None
            or utc(row.execution_lease_expires_at) <= now):
        session.rollback()
        raise ExecutionOwnershipLost(lease.job_id)
    if renew:
        record = session.get(DecisionJobRecord, lease.job_id)
        record.execution_lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)


def claim_expired_execution(session, job_id, principal, *, expected_generation=None, reason=None):
    """Internal claim primitive only; it does not execute or resume any items."""
    if not principal.can("decision_api:execute"):
        raise DecisionApiError("DECISION_JOB_RECOVERY_FORBIDDEN", "当前身份没有决策执行权限", 403)
    try:
        sqlite_write_lock(session)
        record = session.scalar(select(DecisionJobRecord).where(
            DecisionJobRecord.id == job_id, DecisionJobRecord.tenant_id == principal.tenant_id,
        ).with_for_update(nowait=True).execution_options(populate_existing=True))
        if record is None:
            raise DecisionApiError("DECISION_JOB_NOT_FOUND", "批量决策任务不存在", 404)
        if expected_generation is not None and record.execution_generation != expected_generation:
            raise DecisionApiError("DECISION_JOB_GENERATION_CONFLICT", "执行代际已变化，请重新只读核对原任务", 409)
        now = database_now(session)
        if (record.status != "running" or not record.execution_token or record.execution_generation < 1
                or record.execution_lease_expires_at is None or utc(record.execution_lease_expires_at) > now):
            raise DecisionApiError("DECISION_JOB_NOT_RECOVERABLE", "原任务没有可接管的已过期执行租约", 409)
        if record.asset_snapshot_json.get("input_capture_version") != "decision-job-input-snapshot-v1":
            raise DecisionApiError("DECISION_JOB_INPUT_SNAPSHOT_MISSING", "历史任务没有固定输入，不能接管", 409)
        from backend.decision_jobs import DecisionJobRepository
        items = session.scalars(select(DecisionJobItemRecord).where(
            DecisionJobItemRecord.job_id == job_id,
        ).order_by(DecisionJobItemRecord.item_index)).all()
        repository = DecisionJobRepository(session)
        repository._verify_item_journal(record, items)
        if expected_generation is not None:
            repository._validate_recovery_inputs(record, items, principal)
        previous = record.execution_generation
        record.execution_generation += 1
        record.execution_token = str(uuid4())
        record.execution_owner = principal.subject
        record.execution_lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        AuditRepository(session).append("decision_job", job_id, "decision_job_execution_reclaimed", principal.subject,
                                        {"previous_generation": previous, "execution_generation": record.execution_generation,
                                         **({"reason": reason} if reason is not None else {})})
        lease = ExecutionLease(job_id, principal.tenant_id, record.execution_token, record.execution_generation)
        session.commit()
        return lease
    except OperationalError as exc:
        session.rollback()
        if getattr(exc.orig, "sqlstate", None) == "55P03" or getattr(exc.orig, "sqlite_errorcode", None) in {5, 6}:
            raise DecisionApiError("DECISION_JOB_EXECUTION_BUSY", "原执行事务仍持有任务锁，请只读核对后再处理", 409) from exc
        raise
    except Exception:
        session.rollback()
        raise
