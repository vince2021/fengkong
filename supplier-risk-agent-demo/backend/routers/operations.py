from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.database import get_db_session
from backend.dependencies import get_document_repository
from backend.repository import ConcurrentUpdateError, DocumentRepository
from backend.release_readiness import load_release_operations
from backend.jobs.sla_scan import SlaScanExecutionConflict, SlaScanLeaseLost, SlaScanLeaseReleaseConflict, SlaScanLeaseReleaseNotFound, SlaScanRetryConflict, SlaScanRetryNotFound, force_release_scan_lease, retry_failed_sla_scan, run_manual_sla_scan
from backend.schemas import DocumentCorrectionActionRequest, PersonalTaskAssignmentRequest, SlaScanLeaseReleaseRequest, SlaScanRetryRequest, SupervisorTaskReleaseRequest, SupervisorTaskReminderRequest
from backend.security import Principal, require_permissions
from backend.sla_monitor import build_operations_summary, build_personal_task_queue, build_team_task_board, list_sla_scan_runs
from backend.task_assignment import TaskAssignmentConflict, TaskAssignmentForbidden, TaskAssignmentNotFound, change_task_assignment, release_task_as_supervisor, remind_task_as_supervisor


router = APIRouter(prefix="/operations", tags=["operations"])


@router.get("/release-readiness")
def release_readiness(
    principal: Principal = Depends(require_permissions("audit:view")),
) -> dict:
    """Expose only the sanitized mounted release report to audit-capable users."""
    return load_release_operations(
        os.getenv("PILOT_READINESS_REPORT_PATH"),
        preflight_path=os.getenv("PILOT_PREFLIGHT_REPORT_PATH"),
        custody_path=os.getenv("PILOT_CUSTODY_MANIFEST_PATH"),
        customer_execution_chain_path=os.getenv("PILOT_CUSTOMER_EXECUTION_CHAIN_PATH"),
        archive_path=os.getenv("PILOT_RELEASE_ARCHIVE_PATH"),
        archive_history_path=os.getenv("PILOT_RELEASE_ARCHIVE_HISTORY_PATH"),
        event_log_path=os.getenv("PILOT_RELEASE_EVENT_LOG_PATH"),
        acceptance_path=os.getenv("PILOT_CUSTOMER_ACCEPTANCE_PATH"),
        evidence_max_age=os.getenv("PILOT_RELEASE_EVIDENCE_MAX_AGE_HOURS"),
        final_acceptance_policy=os.getenv("PILOT_FINAL_ACCEPTANCE_POLICY"),
        final_acceptance_paths={
            "record": os.getenv("PILOT_FINAL_ACCEPTANCE_PATH"),
            "bundle": os.getenv("PILOT_FINAL_BUNDLE_PATH"),
            "reconciliation": os.getenv("PILOT_FINAL_RECONCILIATION_PATH"),
            "signature": os.getenv("PILOT_FINAL_ACCEPTANCE_SIGNATURE_PATH"),
            "trust_directory": os.getenv("PILOT_FINAL_ACCEPTANCE_TRUST_DIRECTORY_PATH"),
            "trust_hash": os.getenv("PILOT_FINAL_ACCEPTANCE_TRUST_DIRECTORY_HASH"),
            "delivery_summary": os.getenv("PILOT_FINAL_DELIVERY_SUMMARY_PATH"),
            "delivery_summary_hash": os.getenv("PILOT_FINAL_DELIVERY_SUMMARY_SHA256"),
        },
        acceptance_sla_policy_path=os.getenv("PILOT_CUSTOMER_ACCEPTANCE_SLA_POLICY_PATH"),
        expected_tenant_id=principal.tenant_id,
        trust_directory_path=os.getenv("PILOT_RELEASE_TRUST_DIRECTORY_PATH"),
        expected_trust_directory_hash=os.getenv("PILOT_RELEASE_TRUST_DIRECTORY_HASH"),
        acceptance_submission_sla_hours=os.getenv("PILOT_CUSTOMER_ACCEPTANCE_SUBMISSION_SLA_HOURS"),
        acceptance_remediation_sla_hours=os.getenv("PILOT_CUSTOMER_ACCEPTANCE_REMEDIATION_SLA_HOURS"),
    )


@router.get("/sla/summary")
def sla_summary(
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("operations:view")),
) -> dict:
    return build_operations_summary(
        session,
        principal.tenant_id,
        recipient_roles=None if "admin" in principal.roles else principal.roles,
        recipient_subject=None if "admin" in principal.roles else principal.subject,
        counterparty_id=principal.counterparty_id if "client" in principal.roles else None,
    )


@router.get("/my-tasks")
def personal_task_queue(
    limit: int = Query(default=200, ge=1, le=500),
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("approvals:view")),
) -> dict:
    return build_personal_task_queue(
        session,
        principal.tenant_id,
        principal.roles,
        principal.counterparty_id if "client" in principal.roles else None,
        actor_subject=principal.subject,
        limit=limit,
    )


@router.post("/my-tasks/{task_type}/{task_id}/assignment")
def update_personal_task_assignment(
    task_type: Literal["approval", "correction"],
    task_id: str,
    request: PersonalTaskAssignmentRequest,
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("approvals:act")),
) -> dict:
    try:
        return change_task_assignment(
            session,
            task_type,
            task_id,
            request.action,
            request.expected_row_version,
            principal,
        )
    except TaskAssignmentNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TaskAssignmentForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TaskAssignmentConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/team-tasks")
def team_task_board(
    limit: int = Query(default=500, ge=1, le=500),
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("operations:view")),
) -> dict:
    return build_team_task_board(
        session,
        principal.tenant_id,
        limit=limit,
        can_manage=principal.can("tasks:manage"),
    )


@router.post("/team-tasks/{task_type}/{task_id}/release")
def supervisor_release_task(
    task_type: Literal["approval", "correction"],
    task_id: str,
    request: SupervisorTaskReleaseRequest,
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("tasks:manage")),
) -> dict:
    try:
        return release_task_as_supervisor(
            session,
            task_type,
            task_id,
            request.expected_row_version,
            request.reason,
            principal,
        )
    except TaskAssignmentNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TaskAssignmentForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TaskAssignmentConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/team-tasks/{task_type}/{task_id}/remind")
def supervisor_remind_task(
    task_type: Literal["approval", "correction", "facility_control", "control_extension"],
    task_id: str,
    request: SupervisorTaskReminderRequest,
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("tasks:manage")),
) -> dict:
    try:
        return remind_task_as_supervisor(
            session,
            task_type,
            task_id,
            request.expected_row_version,
            request.reason,
            principal,
        )
    except TaskAssignmentNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TaskAssignmentForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TaskAssignmentConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/sla/scan")
def scan_sla(
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("sla:scan", "facilities:scan")),
) -> dict:
    try:
        return run_manual_sla_scan(session, principal.tenant_id, actor=principal.name)
    except SlaScanExecutionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (SlaScanLeaseLost, ConcurrentUpdateError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/sla/scans")
def sla_scan_history(
    limit: int = Query(default=10, ge=1, le=100),
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("operations:view")),
) -> dict:
    return list_sla_scan_runs(session, principal.tenant_id, limit=limit)


@router.post("/sla/scans/{run_key}/retry")
def retry_sla_scan(
    run_key: str,
    request: SlaScanRetryRequest,
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("sla:scan", "facilities:scan")),
) -> dict:
    try:
        return retry_failed_sla_scan(session, run_key, principal.name, request.reason)
    except SlaScanRetryNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SlaScanRetryConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SlaScanExecutionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/sla/lease/release")
def release_sla_scan_lease(
    request: SlaScanLeaseReleaseRequest,
    session: Session = Depends(get_db_session),
    principal: Principal = Depends(require_permissions("tasks:manage")),
) -> dict:
    try:
        return force_release_scan_lease(
            session,
            request.expected_execution_id,
            principal.name,
            request.reason,
        )
    except SlaScanLeaseReleaseNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SlaScanLeaseReleaseConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/document-corrections")
def document_correction_workbench(
    active_only: bool = True,
    repository: DocumentRepository = Depends(get_document_repository),
    principal: Principal = Depends(require_permissions("operations:view")),
) -> list[dict]:
    return repository.list_correction_workbench(principal.tenant_id, active_only)


@router.post("/document-corrections/{correction_id}/actions")
def act_on_document_correction(
    correction_id: str,
    request: DocumentCorrectionActionRequest,
    repository: DocumentRepository = Depends(get_document_repository),
    principal: Principal = Depends(require_permissions("corrections:act")),
) -> dict:
    try:
        repository.act_on_correction(
            principal.tenant_id,
            correction_id,
            request.expected_row_version,
            request.action,
            request.reason,
            principal.name,
            request.assigned_role,
            request.extension_hours,
        )
        return next(
            item for item in repository.list_correction_workbench(principal.tenant_id, False)
            if item["id"] == correction_id
        )
    except StopIteration as exc:
        raise HTTPException(status_code=404, detail="补件任务不存在") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConcurrentUpdateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
