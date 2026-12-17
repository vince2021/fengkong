"""Platform four-eyes approval for any effective quality-gate relaxation."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from backend.db_models import TenantDecisionInputPolicyChangeRecord
from backend.decision_input_policy import decision_input_policy_changes, decision_input_policy_hash, normalize_decision_input_policy
from backend.repository import content_hash
from backend.security import Principal
from backend.tenant_admin_repository import TenantAdminError, TenantAdminRepository


class DecisionInputPolicyGovernance:
    def __init__(self, session: Session):
        self.session = session
        self.admin = TenantAdminRepository(session)

    def list_changes(self, tenant_id: str, limit: int = 50) -> list[dict]:
        tenant = self.admin._tenant(tenant_id)
        rows = self.session.scalars(select(TenantDecisionInputPolicyChangeRecord).where(
            TenantDecisionInputPolicyChangeRecord.tenant_id == tenant_id,
        ).order_by(TenantDecisionInputPolicyChangeRecord.created_at.desc(), TenantDecisionInputPolicyChangeRecord.id).limit(limit))
        return [self._view(row, tenant) for row in rows]

    def propose(self, tenant_id: str, payload: dict, principal: Principal) -> dict:
        tenant = self.admin._tenant(tenant_id)
        self.admin._check_version(tenant.row_version, payload["expected_row_version"], "租户")
        current = self.admin._verified_input_policy(tenant)
        candidate = normalize_decision_input_policy({
            "default_mode": payload["default_mode"], "scenario_modes": payload["scenario_modes"],
        })
        if not any(item["direction"] == "relax" for item in decision_input_policy_changes(current, candidate)):
            raise TenantAdminError("DECISION_INPUT_POLICY_REVIEW_NOT_REQUIRED", "本变更没有放宽有效门禁，可使用直接保存入口", 422)
        row = TenantDecisionInputPolicyChangeRecord(
            id=str(uuid4()), tenant_id=tenant_id, status="pending_review",
            base_policy_json=deepcopy(current), base_policy_hash=tenant.decision_input_policy_hash,
            base_policy_version=tenant.decision_input_policy_version, base_tenant_row_version=tenant.row_version,
            candidate_policy_json=candidate, candidate_policy_hash=decision_input_policy_hash(candidate),
            change_reason=payload["reason"], created_by=principal.subject, created_by_name=principal.name,
        )
        row.proposal_hash = content_hash(self._proposal(row))
        self.session.add(row)
        self._commit(row, tenant, "decision_input_policy_change_proposed", principal, payload["reason"], None)
        return self._view(row, tenant)

    def review(self, tenant_id: str, change_id: str, payload: dict, principal: Principal) -> dict:
        tenant, row = self._pending(tenant_id, change_id, payload["expected_row_version"])
        if row.created_by == principal.subject:
            raise TenantAdminError("FOUR_EYES_REQUIRED", "提出人与质量门禁复核人必须为不同人员", 409)
        before = self._view(row, tenant)
        before_tenant = None
        if payload["decision"] == "approve":
            self.admin._verified_input_policy(tenant)
            if not before["integrity_valid"]:
                raise TenantAdminError("DECISION_INPUT_POLICY_CHANGE_INTEGRITY_FAILED", "变更定义或审批基线完整性校验失败", 409)
            if not before["base_current"]:
                raise TenantAdminError("DECISION_INPUT_POLICY_BASE_STALE", "租户或质量策略已变化，须驳回/撤回后重新提交复核", 409)
            before_tenant = self.admin._tenant_snapshot(tenant)
            self.admin._set_input_policy(tenant, row.candidate_policy_json)
            row.applied_policy_version = tenant.decision_input_policy_version
            row.status = "approved"
        else:
            row.status = "rejected"
        row.reviewed_by, row.reviewed_by_name = principal.subject, principal.name
        row.review_comment = payload["comment"]
        row.reviewed_at = datetime.now(timezone.utc)
        self._commit(row, tenant, f"decision_input_policy_change_{row.status}", principal, payload["comment"], before, before_tenant)
        return self._view(row, tenant)

    def cancel(self, tenant_id: str, change_id: str, payload: dict, principal: Principal) -> dict:
        tenant, row = self._pending(tenant_id, change_id, payload["expected_row_version"])
        if row.created_by != principal.subject:
            raise TenantAdminError("DECISION_INPUT_POLICY_CHANGE_OWNER_REQUIRED", "仅提出人可以撤回本变更", 403)
        before = self._view(row, tenant)
        row.status = "cancelled"
        row.review_comment = payload["reason"]
        self._commit(row, tenant, "decision_input_policy_change_cancelled", principal, payload["reason"], before)
        return self._view(row, tenant)

    def _pending(self, tenant_id: str, change_id: str, version: int):
        tenant = self.admin._tenant(tenant_id)
        row = self.session.scalar(select(TenantDecisionInputPolicyChangeRecord).where(
            TenantDecisionInputPolicyChangeRecord.id == change_id,
            TenantDecisionInputPolicyChangeRecord.tenant_id == tenant_id,
        ))
        if row is None:
            raise TenantAdminError("DECISION_INPUT_POLICY_CHANGE_NOT_FOUND", "门禁变更不存在", 404)
        self.admin._check_version(row.row_version, version, "门禁变更")
        if row.status != "pending_review":
            raise TenantAdminError("DECISION_INPUT_POLICY_CHANGE_STATUS_INVALID", "只有待复核变更可以处理", 409)
        return tenant, row

    def _commit(self, row, tenant, event, principal, reason, before, before_tenant=None):
        try:
            self.session.flush()
            if before_tenant is not None:
                self.admin._audit("tenant", tenant.id, "tenant_decision_input_quality_policy_relaxation_approved",
                                  principal, reason, before_tenant, {**self.admin._tenant_snapshot(tenant), "policy_change_id": row.id})
            self.admin._audit("tenant_decision_input_policy_change", row.id, event, principal, reason,
                              before, self._view(row, tenant))
            self.session.commit()
        except (StaleDataError, IntegrityError) as exc:
            self.session.rollback()
            raise TenantAdminError("ROW_VERSION_CONFLICT", "租户/门禁变更已变化或存在待复核变更，请刷新后重试", 409) from exc
        except Exception:
            self.session.rollback()
            raise
        self.session.refresh(row)
        self.session.refresh(tenant)

    @staticmethod
    def _proposal(row) -> dict:
        return {
            "schema_version": "decision-input-policy-change-v1", "id": row.id, "tenant_id": row.tenant_id,
            "base_policy": row.base_policy_json, "base_policy_hash": row.base_policy_hash,
            "base_policy_version": row.base_policy_version, "base_tenant_row_version": row.base_tenant_row_version,
            "candidate_policy": row.candidate_policy_json, "candidate_policy_hash": row.candidate_policy_hash,
            "change_reason": row.change_reason, "created_by": row.created_by,
        }

    @classmethod
    def _view(cls, row, tenant) -> dict:
        try:
            impact = decision_input_policy_changes(row.base_policy_json, row.candidate_policy_json)
            valid = (content_hash(cls._proposal(row)) == row.proposal_hash
                     and decision_input_policy_hash(row.base_policy_json) == row.base_policy_hash
                     and decision_input_policy_hash(row.candidate_policy_json) == row.candidate_policy_hash
                     and any(item["direction"] == "relax" for item in impact))
        except (ValueError, TypeError):
            impact, valid = [], False
        return {
            **deepcopy(cls._proposal(row)), "proposal_hash": row.proposal_hash,
            "status": row.status, "impact": impact, "integrity_valid": valid,
            "base_current": tenant.row_version == row.base_tenant_row_version and tenant.decision_input_policy_version == row.base_policy_version and tenant.decision_input_policy_hash == row.base_policy_hash,
            "created_by_name": row.created_by_name, "reviewed_by": row.reviewed_by,
            "reviewed_by_name": row.reviewed_by_name, "review_comment": row.review_comment,
            "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
            "applied_policy_version": row.applied_policy_version, "row_version": row.row_version,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
