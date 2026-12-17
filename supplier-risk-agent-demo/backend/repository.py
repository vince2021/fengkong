from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from uuid import uuid4

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.orm.exc import StaleDataError
from backend.business_time import utc_storage_timestamp
from backend.db_models import TenantDecisionInputPolicyChangeRecord
from backend.db_models import SupervisedValidationAttachmentRecord

from backend.db_models import ApprovalCaseRecord, AuditEventRecord, AuthorityPolicyActivationRunRecord, AuthorityPolicyEvidenceAnchorRecord, CounterpartyImportBatchRecord, CounterpartyImportMappingTemplateRecord, CreditAuthorityPolicyRecord, CreditCalibrationPlan, CreditCalibrationRun, CreditFacilityRecord, CreditReportRecord, CreditUsageRecord, DecisionExecutionRecord, DecisionJobRecord, DecisionJobItemRecord, DecisionPipelineDefinition, DecisionVarianceRecord, DecisionWebhookDeliveryRecord, DocumentCorrectionRecord, DocumentRecord, EnterpriseDataFieldRecord, EnterpriseDataImportRecord, EnterpriseDataResolutionRecord, EnterpriseIndicatorObservationRecord, FacilityAlertRecord, FacilityControlConditionRecord, FacilityControlExtensionRecord, IndicatorDefinition, ModelChangeRecord, ModelGovernanceNotificationRecord, ModelMonitoringIssueRecord, ModelMonitoringRunRecord, ModelMonitoringScheduleRecord, ModelOutcomeImportRecord, ModelOutcomeRecord, ModelReleaseRecord, ModelRiskAcceptanceRecord, ModelRiskReacceptanceRecord, ModelSnapshotRecord, ModelValidationReportIssuanceRecord, NotificationRecord, PortfolioRatingBatchRecord, ProductPackageRecord, RatingRunRecord, RiskEventRecord, RuleCenterReleasePackage, RuleCenterReleasePackageMember, RuleCenterReplayComparisonException, RuleCenterReplayComparisonRun, RuleCenterReplayDataset, RuleCenterReplayDatasetSnapshot, RuleCenterReplayRun, RuleDefinition, RuleSetDefinition, ScorecardDevelopmentRun, ScorecardValidationPolicy, SlaScanLeaseRecord, TenantAssetBindingRecord, TenantAssetOverrideRecord, TenantEntitlementLifecycleRunRecord, TenantEntitlementRecord, TenantModelRiskPolicyRecord, TenantMonitoringDiffCaseRecord, TenantMonitoringRunRecord, TenantNotificationChannelRecord, TenantNotificationDeliveryRecord, TenantOutcomeImportBatchRecord, TenantOutcomeLabelDefinitionRecord, TenantOutcomeLabelRecord, TenantRolloutEvaluationRecord, TenantRolloutPolicyRecord, TenantRolloutScanRecord, TenantRoutingDecisionRecord, TenantSupervisedEvaluationRecord, TenantSupervisedUpgradeDecisionRecord, TenantUsageDailyRecord, TenantUsageStatementRecord
from backend.document_correction_sla import MAX_CORRECTION_EXTENSION_COUNT, MAX_TOTAL_CORRECTION_EXTENSION_HOURS, MIN_MANUAL_REMINDER_INTERVAL_SECONDS, as_utc as correction_as_utc, correction_sla_snapshot, correction_sla_window
from backend.enterprise_data_governance import SOURCE_PRIORITIES, build_quality_summary, choose_effective_field, flatten_payload, freshness_days, freshness_status, source_priority, unflatten_fields, value_type
from backend.label_evidence import normalize_label_evidence
from backend.security import APPROVAL_STAGE_ROLES
from backend.task_lease import assignment_is_active, clear_assignment
from backend.model_evidence_transactions import model_governance_command
from rating.approval_workflow import STAGE_SLA_HOURS, stage_label
from rating.credit_inputs import credit_amount, credit_days
from rating.credit_policy import REVIEW_INTERVAL_DAYS, validate_final_strategy_values
from rating.risk_screening_policy import get_risk_screening_policy
from rating.template_resolver import resolve_template


BASE_DIR = Path(__file__).resolve().parents[1]
PLATFORM_INTERNAL_TENANT_ID = "tenant-platform-internal"


PLATFORM_AUDIT_AGGREGATE_TYPES = frozenset({
    "api_client",
    "authority_policy",
    "authority_policy_activation_run",
    "authority_policy_evidence_anchor",
    "credit_calibration_plan",
    "indicator_definition",
    "model_change",
    "model_governance_notification",
    "model_monitoring_issue",
    "model_monitoring_run",
    "model_monitoring_schedule",
    "model_outcome",
    "model_outcome_import",
    "model_release",
    "pipeline_definition",
    "product_package",
    "rule_center_change",
    "rule_center_release_package",
    "rule_definition",
    "rule_set_definition",
    "scorecard_change",
    "scorecard_development_run",
    "scorecard_monitoring_bulk_assignment",
    "scorecard_monitoring_saved_view",
    "scorecard_monitoring_scheduler_run",
    "scorecard_monitoring_sla_policy",
    "scorecard_validation_monitoring_event",
    "scorecard_validation_monitoring_plan",
    "scorecard_validation_policy",
    "sla_scan_execution",
    "sla_scan_failure",
    "sla_scan_skip",
    "tenant",
    "tenant_decision_input_policy_change",
    "tenant_entitlement_lifecycle_run",
    "tenant_membership",
})
PLATFORM_AUDIT_AGGREGATE_PREFIXES = (
    "authority_policy",
    "model_",
    "rule_center_",
    "scorecard_",
)


TENANT_AUDIT_AGGREGATE_MODELS = {
    "approval_case": (ApprovalCaseRecord, "case_id"),
    "credit_facility": (CreditFacilityRecord, "id"),
    "credit_report": (CreditReportRecord, "id"),
    "decision_job": (DecisionJobRecord, "id"),
    "document": (DocumentRecord, "id"),
    "document_correction": (DocumentCorrectionRecord, "id"),
    "enterprise_data_import": (EnterpriseDataImportRecord, "id"),
    "enterprise_data_resolution": (EnterpriseDataResolutionRecord, "id"),
    "enterprise_indicator_observation": (EnterpriseIndicatorObservationRecord, "id"),
    "facility_control_condition": (FacilityControlConditionRecord, "id"),
    "notification": (NotificationRecord, "id"),
    "portfolio_rating_batch": (PortfolioRatingBatchRecord, "id"),
    "rating_run": (RatingRunRecord, "id"),
    # These are tenant-owned evidence, despite the platform's generic model_
    # prefix. Resolve the stored owner before considering that prefix.
    "model_validation_attachment": (SupervisedValidationAttachmentRecord, "id"),
    "model_validation_report_issuance": (ModelValidationReportIssuanceRecord, "id"),
    "model_risk_acceptance": (ModelRiskAcceptanceRecord, "id"),
    "model_risk_reacceptance": (ModelRiskReacceptanceRecord, "id"),
    "rule_center_replay": (RuleCenterReplayRun, "id"),
    "rule_center_replay_comparison": (RuleCenterReplayComparisonRun, "id"),
    "rule_center_replay_comparison_exception": (RuleCenterReplayComparisonException, "id"),
    "rule_center_replay_dataset": (RuleCenterReplayDataset, "id"),
    "tenant_asset_binding": (TenantAssetBindingRecord, "id"),
    "tenant_asset_override": (TenantAssetOverrideRecord, "id"),
    "tenant_entitlement": (TenantEntitlementRecord, "id"),
    "tenant_model_risk_policy": (TenantModelRiskPolicyRecord, "id"),
    "tenant_outcome_label": (TenantOutcomeLabelRecord, "id"),
    "tenant_outcome_label_definition": (TenantOutcomeLabelDefinitionRecord, "id"),
    "tenant_outcome_import": (TenantOutcomeImportBatchRecord, "id"),
    "tenant_rollout_policy": (TenantRolloutPolicyRecord, "id"),
    "tenant_rollout_evaluation": (TenantRolloutEvaluationRecord, "id"),
    "tenant_routing_decision": (TenantRoutingDecisionRecord, "id"),
    "tenant_supervised_evaluation": (TenantSupervisedEvaluationRecord, "id"),
    "tenant_monitoring_diff_case": (TenantMonitoringDiffCaseRecord, "id"),
    "tenant_monitoring_run": (TenantMonitoringRunRecord, "id"),
    "tenant_notification_channel": (TenantNotificationChannelRecord, "id"),
    "tenant_notification_delivery": (TenantNotificationDeliveryRecord, "id"),
    "tenant_supervised_upgrade_decision": (TenantSupervisedUpgradeDecisionRecord, "id"),
}


COMPOSITE_TENANT_AUDIT_AGGREGATE_TYPES = frozenset({
    "counterparty",
    "counterparty_import",
    "counterparty_import_mapping",
    "decision_execution",
    "model_risk_review_scan",
    "monitoring_diff_case_sla_scan",
    "tenant_model_risk_reacceptance_review_scan",
})


DYNAMIC_TENANT_AUDIT_AGGREGATE_TYPES = frozenset({"post_credit_scan", "sla_scan"})
PAYLOAD_TENANT_AUDIT_AGGREGATE_TYPES = frozenset({
    "model_risk_review_assignment",
    "model_risk_review_assignment_batch",
    "model_risk_review_delegation",
    "model_risk_review_operations",
    "notification_delivery_dispatch",
})


class ConcurrentUpdateError(RuntimeError):
    pass


class TaskOwnershipConflict(RuntimeError):
    pass


class AuditTenantResolutionError(RuntimeError):
    pass


def content_hash(value) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def replace_asset_config(record, config: dict) -> None:
    # Python's equality merges False/0, True/1 and integers/floats. Asset
    # integrity hashes distinguish them, so ORM dirty tracking must too.
    changed = content_hash(record.config_json) != content_hash(config)
    record.config_json = deepcopy(config)
    if changed:
        flag_modified(record, "config_json")


def audit_event_hash(
    *,
    event_id: str,
    tenant_id: str,
    scope_type: str,
    aggregate_type: str,
    aggregate_id: str,
    event_type: str,
    actor: str,
    payload: dict,
    previous_hash: str,
) -> str:
    return content_hash({
        "id": event_id,
        "tenant_id": tenant_id,
        "scope_type": scope_type,
        "aggregate_type": aggregate_type,
        "aggregate_id": aggregate_id,
        "event_type": event_type,
        "actor": actor,
        "payload": payload,
        "previous_hash": previous_hash,
    })


def _materialize_model_runtime_defaults(config: dict) -> dict:
    materialized = deepcopy(config)
    materialized["risk_screening_policy"] = get_risk_screening_policy(materialized)
    return materialized


class DemoRepository:
    def __init__(self) -> None:
        self._counterparties = self._load_json(BASE_DIR / "data" / "counterparties.json")
        self._templates = self._load_json(BASE_DIR / "data" / "model_templates.json")["templates"]
        monitoring_path = BASE_DIR / "data" / "model_monitoring_history.json"
        self._model_monitoring = self._load_json(monitoring_path).get("datasets", {}) if monitoring_path.exists() else {}

    def list_counterparties(self) -> list[dict]:
        return deepcopy(self._counterparties)

    def get_counterparty(self, counterparty_id: str) -> dict | None:
        item = next((row for row in self._counterparties if row["id"] == counterparty_id), None)
        return deepcopy(item) if item else None

    def get_raw_profile(self, counterparty_id: str) -> dict | None:
        counterparty = self.get_counterparty(counterparty_id)
        profile_id = (counterparty or {}).get("data_quality", {}).get("raw_profile_id")
        if not profile_id:
            return None
        profile_dir = BASE_DIR / "data" / "raw_enterprise_profiles"
        for path in profile_dir.glob("*.json"):
            profile = self._load_json(path)
            if profile.get("profile_id") == profile_id:
                return deepcopy(profile)
        return None

    def get_model_monitoring_dataset(self, template_key: str) -> dict | None:
        dataset = self._model_monitoring.get(template_key)
        return deepcopy(dataset) if dataset else None

    def get_template(self, template_key: str) -> dict | None:
        if template_key not in self._templates:
            return None
        return resolve_template(template_key, self._templates)

    def list_templates(self) -> list[dict]:
        return [
            {
                "key": key,
                "name": resolve_template(key, self._templates)["name"],
                "version": resolve_template(key, self._templates)["version"],
            }
            for key in self._templates
        ]

    @staticmethod
    def _load_json(path: Path):
        return json.loads(path.read_text(encoding="utf-8"))


class EnterpriseDataRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def create_import(self, tenant_id: str, payload: dict, actor: str) -> tuple[dict, bool]:
        payload_hash = content_hash({key: value for key, value in payload.items() if key != "import_key"})
        existing = self.session.scalars(select(EnterpriseDataImportRecord).where(
            EnterpriseDataImportRecord.tenant_id == tenant_id,
            EnterpriseDataImportRecord.import_key == payload["import_key"],
        )).first()
        if existing:
            if existing.payload_hash != payload_hash:
                raise ValueError("导入任务编号已存在，但载荷内容不一致")
            return _enterprise_import_to_dict(existing), True

        flat = flatten_payload(payload["payload"])
        import_source_priority = SOURCE_PRIORITIES[payload["source_type"]]
        observed_at = payload["as_of_date"]
        existing_rows = self.list_fields(tenant_id, payload["counterparty_id"])
        grouped: dict[str, list[dict]] = {}
        for item in existing_rows:
            grouped.setdefault(item["field_path"], []).append(item)
        evidence_map = payload.get("field_evidence", {})
        field_rows: list[dict] = []
        for field_path, value in flat.items():
            field_source_priority = source_priority(payload["source_type"], field_path)
            value_hash = content_hash(value)
            previous = choose_effective_field(grouped.get(field_path, []))
            if not previous or previous["value_hash"] == value_hash:
                conflict = "none"
            elif field_source_priority > int(previous["source_priority"]):
                conflict = "overrides_lower_priority"
            else:
                conflict = "requires_review"
            evidence = evidence_map.get(field_path, {})
            field_rows.append({
                "id": str(uuid4()),
                "tenant_id": tenant_id,
                "counterparty_id": payload["counterparty_id"],
                "field_path": field_path,
                "value": deepcopy(value),
                "value_hash": value_hash,
                "value_type": value_type(value),
                "source_type": payload["source_type"],
                "source_name": payload["source_name"],
                "source_priority": field_source_priority,
                "evidence_reference": str(evidence.get("reference") or payload["evidence_reference"]),
                "evidence_locator": str(evidence.get("locator") or "") or None,
                "observed_at": observed_at,
                "freshness_days": freshness_days(field_path),
                "freshness_status": freshness_status(field_path, observed_at),
                "validation_status": "valid",
                "conflict_status": conflict,
            })
        all_paths = set(grouped) | set(flat)
        quality = build_quality_summary(field_rows, all_paths)
        status = "accepted_with_conflicts" if quality["conflict_count"] else "accepted"
        record = EnterpriseDataImportRecord(
            id=str(uuid4()), tenant_id=tenant_id, import_key=payload["import_key"], counterparty_id=payload["counterparty_id"],
            source_type=payload["source_type"], source_name=payload["source_name"], source_priority=import_source_priority,
            schema_version=payload["schema_version"], as_of_date=observed_at,
            evidence_reference=payload["evidence_reference"], payload_hash=payload_hash, status=status,
            field_count=quality["field_count"], conflict_count=quality["conflict_count"], stale_count=quality["stale_count"],
            invalid_count=quality["invalid_count"], quality_score=Decimal(str(quality["quality_score"])),
            quality_json=deepcopy(quality), created_by=actor,
        )
        try:
            self.session.add(record)
            self.session.flush()
            for item in field_rows:
                self.session.add(EnterpriseDataFieldRecord(
                    id=item["id"], tenant_id=tenant_id, import_id=record.id, counterparty_id=item["counterparty_id"], field_path=item["field_path"],
                    value_json=deepcopy(item["value"]), value_hash=item["value_hash"], value_type=item["value_type"],
                    source_type=item["source_type"], source_name=item["source_name"], source_priority=item["source_priority"],
                    evidence_reference=item["evidence_reference"], evidence_locator=item["evidence_locator"], observed_at=item["observed_at"],
                    freshness_days=item["freshness_days"], freshness_status=item["freshness_status"], validation_status=item["validation_status"],
                    conflict_status=item["conflict_status"],
                ))
            self.session.flush()
            self.audit.append("enterprise_data_import", record.id, "enterprise_data_imported", actor, {
                "tenant_id": tenant_id, "import_key": record.import_key, "counterparty_id": record.counterparty_id, "source_type": record.source_type,
                "status": record.status, "field_count": record.field_count, "conflict_count": record.conflict_count,
                "stale_count": record.stale_count, "quality_score": float(record.quality_score), "payload_hash": record.payload_hash,
            })
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            concurrent = self.session.scalars(select(EnterpriseDataImportRecord).where(
                EnterpriseDataImportRecord.tenant_id == tenant_id,
                EnterpriseDataImportRecord.import_key == payload["import_key"],
            )).first()
            if concurrent and concurrent.payload_hash == payload_hash:
                return _enterprise_import_to_dict(concurrent), True
            raise ConcurrentUpdateError("企业数据导入发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _enterprise_import_to_dict(record), False

    def list_imports(self, tenant_id: str, counterparty_id: str | None = None, limit: int = 50) -> list[dict]:
        statement = select(EnterpriseDataImportRecord).where(
            EnterpriseDataImportRecord.tenant_id == tenant_id,
        ).order_by(EnterpriseDataImportRecord.created_at.desc(), EnterpriseDataImportRecord.id.desc())
        if counterparty_id:
            statement = statement.where(EnterpriseDataImportRecord.counterparty_id == counterparty_id)
        return [_enterprise_import_to_dict(item) for item in self.session.scalars(statement.limit(limit)).all()]

    def list_fields(self, tenant_id: str, counterparty_id: str, field_path: str | None = None) -> list[dict]:
        statement = select(EnterpriseDataFieldRecord).where(
            EnterpriseDataFieldRecord.tenant_id == tenant_id,
            EnterpriseDataFieldRecord.counterparty_id == counterparty_id,
        )
        if field_path:
            statement = statement.where(EnterpriseDataFieldRecord.field_path == field_path)
        statement = statement.order_by(EnterpriseDataFieldRecord.observed_at.desc(), EnterpriseDataFieldRecord.created_at.desc(), EnterpriseDataFieldRecord.id.desc())
        return [_enterprise_field_to_dict(item) for item in self.session.scalars(statement).all()]

    def list_resolutions(self, tenant_id: str, counterparty_id: str, field_path: str | None = None) -> list[dict]:
        statement = select(EnterpriseDataResolutionRecord).where(
            EnterpriseDataResolutionRecord.tenant_id == tenant_id,
            EnterpriseDataResolutionRecord.counterparty_id == counterparty_id,
        )
        if field_path:
            statement = statement.where(EnterpriseDataResolutionRecord.field_path == field_path)
        statement = statement.order_by(EnterpriseDataResolutionRecord.created_at.desc(), EnterpriseDataResolutionRecord.id.desc())
        return [_enterprise_resolution_to_dict(item) for item in self.session.scalars(statement).all()]

    def get_resolution(self, tenant_id: str, resolution_id: str) -> dict | None:
        record = self.session.scalars(select(EnterpriseDataResolutionRecord).where(
            EnterpriseDataResolutionRecord.tenant_id == tenant_id,
            EnterpriseDataResolutionRecord.id == resolution_id,
        )).first()
        return _enterprise_resolution_to_dict(record) if record else None

    def list_conflicts(self, tenant_id: str, counterparty_id: str) -> list[dict]:
        grouped: dict[str, list[dict]] = {}
        for item in self.list_fields(tenant_id, counterparty_id):
            grouped.setdefault(item["field_path"], []).append(item)
        resolutions_by_path: dict[str, list[dict]] = {}
        for item in self.list_resolutions(tenant_id, counterparty_id):
            resolutions_by_path.setdefault(item["field_path"], []).append(item)
        conflicts = []
        for field_path, candidates in sorted(grouped.items()):
            if len({item["value_hash"] for item in candidates}) <= 1:
                continue
            snapshot_hash = _candidate_snapshot_hash(candidates)
            resolutions = resolutions_by_path.get(field_path, [])
            approved = next((item for item in resolutions if item["status"] == "approved" and item["candidate_snapshot_hash"] == snapshot_hash), None)
            pending = next((item for item in resolutions if item["status"] == "pending_review" and item["candidate_snapshot_hash"] == snapshot_hash), None)
            automatic = choose_effective_field(candidates)
            effective_id = approved["selected_field_id"] if approved else automatic["id"] if automatic else None
            prior_approved = next((item for item in resolutions if item["status"] == "approved"), None)
            status = "resolved" if approved else "pending_review" if pending else "reopened" if prior_approved else "unresolved"
            current_resolution = approved or pending or prior_approved
            conflicts.append({
                "tenant_id": tenant_id,
                "counterparty_id": counterparty_id,
                "field_path": field_path,
                "status": status,
                "candidate_snapshot_hash": snapshot_hash,
                "automatic_field_id": automatic["id"] if automatic else None,
                "effective_field_id": effective_id,
                "is_resolved": bool(approved),
                "is_pending": bool(pending),
                "resolution": {**current_resolution, "is_current_snapshot": current_resolution["candidate_snapshot_hash"] == snapshot_hash} if current_resolution else None,
                "candidates": [{**item, "is_effective": item["id"] == effective_id} for item in candidates],
            })
        return conflicts

    def create_resolution(self, tenant_id: str, payload: dict, actor: str, actor_name: str) -> tuple[dict, bool]:
        candidates = self.list_fields(tenant_id, payload["counterparty_id"], payload["field_path"])
        if len({item["value_hash"] for item in candidates}) <= 1:
            raise ValueError("当前字段不存在需要裁决的候选值冲突")
        selected = next((item for item in candidates if item["id"] == payload["selected_field_id"]), None)
        if not selected:
            raise ValueError("所选候选值不属于当前企业与字段")
        snapshot_hash = _candidate_snapshot_hash(candidates)
        pending = self.session.scalars(
            select(EnterpriseDataResolutionRecord).where(
                EnterpriseDataResolutionRecord.tenant_id == tenant_id,
                EnterpriseDataResolutionRecord.counterparty_id == payload["counterparty_id"],
                EnterpriseDataResolutionRecord.field_path == payload["field_path"],
                EnterpriseDataResolutionRecord.status == "pending_review",
            )
        ).first()
        if pending:
            if pending.candidate_snapshot_hash != snapshot_hash:
                pending.status = "superseded"
                self.audit.append("enterprise_data_resolution", pending.id, "enterprise_data_resolution_expired", actor, {
                    "tenant_id": tenant_id, "counterparty_id": pending.counterparty_id, "field_path": pending.field_path,
                    "previous_candidate_snapshot_hash": pending.candidate_snapshot_hash,
                    "current_candidate_snapshot_hash": snapshot_hash,
                    "reason": "new_candidate_evidence",
                })
                self.session.flush()
            elif pending.selected_field_id == selected["id"] and pending.created_by == actor:
                return _enterprise_resolution_to_dict(pending), True
            else:
                raise ValueError("该字段已有待审核裁决，请先完成审核")
        current_approved = self.session.scalars(
            select(EnterpriseDataResolutionRecord).where(
                EnterpriseDataResolutionRecord.tenant_id == tenant_id,
                EnterpriseDataResolutionRecord.counterparty_id == payload["counterparty_id"],
                EnterpriseDataResolutionRecord.field_path == payload["field_path"],
                EnterpriseDataResolutionRecord.status == "approved",
                EnterpriseDataResolutionRecord.candidate_snapshot_hash == snapshot_hash,
            )
        ).first()
        if current_approved:
            raise ValueError("当前候选值快照已经完成裁决")
        record = EnterpriseDataResolutionRecord(
            id=str(uuid4()), tenant_id=tenant_id, counterparty_id=payload["counterparty_id"], field_path=payload["field_path"],
            selected_field_id=selected["id"], selected_value_json=deepcopy(selected["value"]), selected_value_hash=selected["value_hash"],
            candidate_snapshot_hash=snapshot_hash, candidate_count=len(candidates), reason_category=payload["reason_category"],
            rationale=payload["rationale"], status="pending_review", created_by=actor, created_by_name=actor_name,
        )
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("enterprise_data_resolution", record.id, "enterprise_data_resolution_submitted", actor, {
                "tenant_id": tenant_id, "counterparty_id": record.counterparty_id, "field_path": record.field_path,
                "selected_field_id": record.selected_field_id, "selected_value_hash": record.selected_value_hash,
                "candidate_snapshot_hash": record.candidate_snapshot_hash, "reason_category": record.reason_category,
            })
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("字段冲突裁决提交发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _enterprise_resolution_to_dict(record), False

    def review_resolution(self, tenant_id: str, resolution_id: str, expected_row_version: int, decision: str, comment: str, actor: str, actor_name: str) -> dict:
        record = self.session.scalars(select(EnterpriseDataResolutionRecord).where(
            EnterpriseDataResolutionRecord.tenant_id == tenant_id,
            EnterpriseDataResolutionRecord.id == resolution_id,
        )).first()
        if not record:
            raise LookupError("字段冲突裁决不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("字段冲突裁决已被更新，请刷新后重试")
        if record.status != "pending_review":
            raise ValueError("只有待审核的字段冲突裁决可以评审")
        if record.created_by == actor:
            raise PermissionError("字段冲突裁决的提议人与审核人必须分离")
        candidates = self.list_fields(tenant_id, record.counterparty_id, record.field_path)
        if _candidate_snapshot_hash(candidates) != record.candidate_snapshot_hash:
            raise ConcurrentUpdateError("候选值集合已发生变化，请重新发起字段冲突裁决")
        if decision == "approve":
            previous = self.session.scalars(
                select(EnterpriseDataResolutionRecord).where(
                    EnterpriseDataResolutionRecord.tenant_id == tenant_id,
                    EnterpriseDataResolutionRecord.counterparty_id == record.counterparty_id,
                    EnterpriseDataResolutionRecord.field_path == record.field_path,
                    EnterpriseDataResolutionRecord.status == "approved",
                )
            ).all()
            for item in previous:
                item.status = "superseded"
            record.status = "approved"
        else:
            record.status = "rejected"
        record.reviewed_by = actor
        record.reviewed_by_name = actor_name
        record.reviewed_at = datetime.now(timezone.utc)
        record.review_comment = comment
        try:
            self.session.flush()
            self.audit.append("enterprise_data_resolution", record.id, "enterprise_data_resolution_approved" if decision == "approve" else "enterprise_data_resolution_rejected", actor, {
                "tenant_id": tenant_id, "counterparty_id": record.counterparty_id, "field_path": record.field_path,
                "selected_field_id": record.selected_field_id, "candidate_snapshot_hash": record.candidate_snapshot_hash,
                "decision": decision, "comment": comment,
            })
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("字段冲突裁决审核发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _enterprise_resolution_to_dict(record)

    def build_profile(self, tenant_id: str, counterparty_id: str) -> dict:
        fields = self.list_fields(tenant_id, counterparty_id)
        grouped: dict[str, list[dict]] = {}
        for item in fields:
            grouped.setdefault(item["field_path"], []).append(item)
        resolutions_by_path: dict[str, list[dict]] = {}
        for item in self.list_resolutions(tenant_id, counterparty_id):
            resolutions_by_path.setdefault(item["field_path"], []).append(item)
        effective_rows = []
        unresolved_conflicts = []
        resolved_conflicts = []
        pending_resolutions = []
        all_conflicts = []
        for field_path, candidates in grouped.items():
            distinct_values = len({item["value_hash"] for item in candidates}) > 1
            snapshot_hash = _candidate_snapshot_hash(candidates)
            resolutions = resolutions_by_path.get(field_path, [])
            approved = next((item for item in resolutions if item["status"] == "approved" and item["candidate_snapshot_hash"] == snapshot_hash), None)
            pending = next((item for item in resolutions if item["status"] == "pending_review" and item["candidate_snapshot_hash"] == snapshot_hash), None)
            automatic = choose_effective_field(candidates)
            selected = next((item for item in candidates if approved and item["id"] == approved["selected_field_id"]), None) or automatic
            if not selected:
                continue
            if distinct_values:
                all_conflicts.append(field_path)
                if approved:
                    resolved_conflicts.append(field_path)
                else:
                    unresolved_conflicts.append(field_path)
                if pending:
                    pending_resolutions.append(field_path)
            effective_rows.append({
                **selected,
                "selection_method": "approved_resolution" if approved else "automatic",
                "resolution_id": approved["id"] if approved else None,
                "unresolved_conflict": bool(distinct_values and not approved),
            })
        effective_rows.sort(key=lambda item: item["field_path"])
        effective_ids = {item["id"] for item in effective_rows}
        conflict_paths = sorted(unresolved_conflicts)
        quality = build_quality_summary(effective_rows, set(grouped), conflict_count=len(conflict_paths))
        sections: dict[str, int] = {}
        for item in effective_rows:
            section = item["field_path"].split(".", 1)[0]
            sections[section] = sections.get(section, 0) + 1
        imports = self.list_imports(tenant_id, counterparty_id)
        return {
            "tenant_id": tenant_id,
            "counterparty_id": counterparty_id,
            "profile": unflatten_fields(effective_rows),
            "summary": {
                **quality, "import_count": len(imports), "source_count": len({item["source_name"] for item in fields}), "sections": sections,
                "total_conflict_count": len(all_conflicts), "resolved_conflict_count": len(resolved_conflicts),
                "pending_resolution_count": len(pending_resolutions), "resolution_count": sum(len(items) for items in resolutions_by_path.values()),
            },
            "effective_fields": [{**item, "is_effective": item["id"] in effective_ids} for item in effective_rows],
            "conflict_paths": conflict_paths,
            "all_conflict_paths": sorted(all_conflicts),
            "resolved_conflict_paths": sorted(resolved_conflicts),
            "pending_resolution_paths": sorted(pending_resolutions),
            "stale_fields": [item for item in effective_rows if item["freshness_status"] == "stale"],
            "recent_imports": imports[:10],
        }

    def lineage(self, tenant_id: str, counterparty_id: str, field_path: str) -> dict:
        candidates = self.list_fields(tenant_id, counterparty_id, field_path)
        snapshot_hash = _candidate_snapshot_hash(candidates)
        resolutions = self.list_resolutions(tenant_id, counterparty_id, field_path)
        approved = next((item for item in resolutions if item["status"] == "approved" and item["candidate_snapshot_hash"] == snapshot_hash), None)
        pending = next((item for item in resolutions if item["status"] == "pending_review" and item["candidate_snapshot_hash"] == snapshot_hash), None)
        automatic = choose_effective_field(candidates)
        effective = next((item for item in candidates if approved and item["id"] == approved["selected_field_id"]), None) or automatic
        return {
            "tenant_id": tenant_id,
            "counterparty_id": counterparty_id,
            "field_path": field_path,
            "effective_field_id": effective["id"] if effective else None,
            "automatic_field_id": automatic["id"] if automatic else None,
            "candidate_snapshot_hash": snapshot_hash,
            "resolution": approved or pending,
            "resolution_status": "resolved" if approved else "pending_review" if pending else "unresolved",
            "candidates": [{**item, "is_effective": bool(effective and item["id"] == effective["id"])} for item in candidates],
        }


class EnterpriseIndicatorObservationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def list(self, tenant_id: str, counterparty_id: str, indicator_id: str | None = None) -> list[dict]:
        statement = select(EnterpriseIndicatorObservationRecord).where(
            EnterpriseIndicatorObservationRecord.tenant_id == tenant_id,
            EnterpriseIndicatorObservationRecord.counterparty_id == counterparty_id,
        )
        if indicator_id:
            statement = statement.where(EnterpriseIndicatorObservationRecord.indicator_id == indicator_id)
        statement = statement.order_by(EnterpriseIndicatorObservationRecord.created_at.desc(), EnterpriseIndicatorObservationRecord.id.desc())
        return [_indicator_observation_to_dict(item) for item in self.session.scalars(statement).all()]

    def get(self, tenant_id: str, observation_id: str) -> dict | None:
        record = self.session.scalars(
            select(EnterpriseIndicatorObservationRecord).where(
                EnterpriseIndicatorObservationRecord.tenant_id == tenant_id,
                EnterpriseIndicatorObservationRecord.id == observation_id,
            )
        ).first()
        return _indicator_observation_to_dict(record) if record else None

    def effective(self, tenant_id: str, counterparty_id: str) -> list[dict]:
        rows = self.session.scalars(
            select(EnterpriseIndicatorObservationRecord)
            .where(
                EnterpriseIndicatorObservationRecord.tenant_id == tenant_id,
                EnterpriseIndicatorObservationRecord.counterparty_id == counterparty_id,
                EnterpriseIndicatorObservationRecord.status == "verified",
            )
            .order_by(EnterpriseIndicatorObservationRecord.reviewed_at.desc(), EnterpriseIndicatorObservationRecord.created_at.desc(), EnterpriseIndicatorObservationRecord.id.desc())
        ).all()
        selected: dict[str, EnterpriseIndicatorObservationRecord] = {}
        for row in rows:
            selected.setdefault(row.indicator_id, row)
        return [_indicator_observation_to_dict(item) for item in selected.values()]

    def create(self, tenant_id: str, payload: dict, actor: str, actor_name: str) -> dict:
        pending = self.session.scalars(
            select(EnterpriseIndicatorObservationRecord).where(
                EnterpriseIndicatorObservationRecord.tenant_id == tenant_id,
                EnterpriseIndicatorObservationRecord.counterparty_id == payload["counterparty_id"],
                EnterpriseIndicatorObservationRecord.indicator_id == payload["indicator_id"],
                EnterpriseIndicatorObservationRecord.status == "pending_review",
            )
        ).first()
        if pending:
            raise ValueError("该企业指标已有待复核数据，请先完成复核")
        record = EnterpriseIndicatorObservationRecord(
            id=str(uuid4()), tenant_id=tenant_id, counterparty_id=payload["counterparty_id"], indicator_id=payload["indicator_id"],
            indicator_name=payload["indicator_name"], values_json=deepcopy(payload["values"]),
            definition_snapshot_json=deepcopy(payload.get("definition_snapshot")),
            definition_snapshot_hash=content_hash(payload["definition_snapshot"]) if payload.get("definition_snapshot") else None,
            values_hash=content_hash(payload["values"]), evidence_document_id=payload.get("evidence_document_id"),
            evidence_reference=payload["evidence_reference"], observed_at=payload["observed_at"],
            status="pending_review", created_by=actor, created_by_name=actor_name,
        )
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("enterprise_indicator_observation", record.id, "indicator_observation_submitted", actor, {
                "tenant_id": record.tenant_id, "counterparty_id": record.counterparty_id, "indicator_id": record.indicator_id,
                "values_hash": record.values_hash, "evidence_document_id": record.evidence_document_id,
                "definition_snapshot_hash": record.definition_snapshot_hash,
            })
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("指标数据提交发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _indicator_observation_to_dict(record)

    def review(self, tenant_id: str, observation_id: str, expected_row_version: int, decision: str, comment: str, actor: str, actor_name: str) -> dict:
        record = self.session.scalars(
            select(EnterpriseIndicatorObservationRecord).where(
                EnterpriseIndicatorObservationRecord.tenant_id == tenant_id,
                EnterpriseIndicatorObservationRecord.id == observation_id,
            )
        ).first()
        if not record:
            raise LookupError("指标数据记录不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("指标数据已被更新，请刷新后重试")
        if record.status != "pending_review":
            raise ValueError("只有待复核指标数据可以审核")
        if record.created_by == actor:
            raise PermissionError("指标数据提交人与复核人必须分离")
        if decision == "verify":
            previous = self.session.scalars(
                select(EnterpriseIndicatorObservationRecord).where(
                    EnterpriseIndicatorObservationRecord.tenant_id == tenant_id,
                    EnterpriseIndicatorObservationRecord.counterparty_id == record.counterparty_id,
                    EnterpriseIndicatorObservationRecord.indicator_id == record.indicator_id,
                    EnterpriseIndicatorObservationRecord.status == "verified",
                )
            ).all()
            for item in previous:
                item.status = "superseded"
            record.status = "verified"
        else:
            record.status = "rejected"
        record.reviewed_by = actor
        record.reviewed_by_name = actor_name
        record.reviewed_at = datetime.now(timezone.utc)
        record.review_comment = comment
        try:
            self.session.flush()
            self.audit.append("enterprise_indicator_observation", record.id, f"indicator_observation_{record.status}", actor, {
                "tenant_id": record.tenant_id, "counterparty_id": record.counterparty_id, "indicator_id": record.indicator_id,
                "decision": decision, "comment": comment, "values_hash": record.values_hash,
                "definition_snapshot_hash": record.definition_snapshot_hash,
            })
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("指标数据复核发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _indicator_observation_to_dict(record)


class _ModelGovernanceRepositoryBase:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def get_config(self, demo_repository: DemoRepository, template_key: str, version: str | None = None) -> dict | None:
        statement = select(ModelReleaseRecord).where(ModelReleaseRecord.template_key == template_key)
        if version:
            statement = statement.where(ModelReleaseRecord.model_version == version)
        else:
            statement = statement.where(ModelReleaseRecord.is_active.is_(True))
        release = self.session.scalars(statement.order_by(ModelReleaseRecord.published_at.desc())).first()
        if release:
            config = deepcopy(release.config_json)
            return _materialize_model_runtime_defaults(config)
        base = demo_repository.get_template(template_key)
        if not base or (version and base.get("version") != version):
            return None
        return _materialize_model_runtime_defaults(base)

    def list_changes(self, template_key: str | None = None) -> list[dict]:
        statement = (
            select(ModelChangeRecord)
            .where(ModelChangeRecord.entity_type == "model")
            .order_by(ModelChangeRecord.created_at.desc(), ModelChangeRecord.id.desc())
        )
        if template_key:
            statement = statement.where(ModelChangeRecord.template_key == template_key)
        return [self._change_to_dict(record) for record in self.session.scalars(statement).all()]

    def get_change(self, change_id: str) -> dict | None:
        record = self.session.get(ModelChangeRecord, change_id)
        return (
            self._change_to_dict(record)
            if record and record.entity_type == "model"
            else None
        )

    def create_change(self, payload: dict, actor_subject: str, actor_name: str, *, commit: bool = True) -> dict:
        self._assert_model_configuration(payload["config"], payload["validation"])
        scorecard_evidence = deepcopy(payload.get("scorecard_validation_evidence") or {})
        calibration_evidence = deepcopy(payload.get("calibration_evidence") or {})
        supervised_evidence = deepcopy(payload.get("supervised_validation_evidence") or {})
        record = ModelChangeRecord(
            id=str(uuid4()),
            template_key=payload["template_key"],
            base_version=payload["base_version"],
            candidate_version=payload["candidate_version"],
            config_json=deepcopy(payload["config"]),
            validation_json=deepcopy(payload["validation"]),
            impact_json=deepcopy(payload["impact"]),
            supervised_validation_evidence_json=supervised_evidence,
            supervised_validation_binding_hash=content_hash(supervised_evidence) if supervised_evidence else None,
            scorecard_validation_run_id=scorecard_evidence.get("validation_run_id"),
            scorecard_validation_evidence_json=scorecard_evidence,
            scorecard_validation_binding_hash=content_hash(scorecard_evidence) if scorecard_evidence else None,
            calibration_snapshot_id=calibration_evidence.get("dataset_snapshot_id"),
            calibration_evidence_json=calibration_evidence,
            calibration_evidence_binding_hash=content_hash(calibration_evidence) if calibration_evidence else None,
            change_reason=payload["change_reason"],
            created_by=actor_subject,
            created_by_name=actor_name,
            entity_type="model",
        )
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("model_change", record.id, "model_change_created", actor_name, {"template_key": record.template_key, "base_version": record.base_version, "candidate_version": record.candidate_version, "config_hash": record.validation_json["config_hash"], "calibration_evidence_hash": calibration_evidence.get("analysis", {}).get("evidence_hash"), "supervised_validation_binding_hash": record.supervised_validation_binding_hash})
            if commit:
                self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("同一模型下候选版本不能重复") from exc
        self.session.refresh(record)
        return self._change_to_dict(record)

    @staticmethod
    def _assert_model_configuration(config: dict, validation: dict) -> None:
        from rating.model_weight_validation import validate_model_weights
        from rating.model_threshold_validation import validate_model_thresholds
        from rating.governed_scorecard import validate_scorecard_binding

        for validator in (validate_model_weights, validate_model_thresholds):
            valid, error = validator(config)
            if not valid:
                raise ValueError(error)
        scorecard_errors = validate_scorecard_binding(config.get("scorecard_binding"))
        if scorecard_errors:
            raise ValueError("评分卡配置校验未通过：" + "；".join(scorecard_errors))
        if content_hash(config) != validation.get("config_hash"):
            raise ValueError("模型配置与校验快照哈希不一致，请重新保存治理草稿")

    def _change_to_dict(self, record: ModelChangeRecord) -> dict:
        result = _model_change_to_dict(record)
        binding = result.get("comparison_evidence") or {}
        comparison_run_id = binding.get("comparison_run_id")
        if comparison_run_id:
            try:
                comparison_repository = RuleCenterReplayComparisonRepository(self.session)
                comparison = comparison_repository._to_dict(
                    comparison_repository._verified_comparison(
                        str(binding.get("tenant_id") or ""), comparison_run_id
                    )
                )
                binding["current_effective_status"] = comparison["effective_status"]
                binding["current_gate"] = comparison["gate"]
                binding["latest_exception"] = comparison["latest_exception"]
            except SQLAlchemyError:
                raise
            except Exception as exc:
                binding["current_effective_status"] = "invalid"
                binding["current_error"] = str(exc)
        if result["config"].get("scorecard_binding"):
            try:
                self._assert_scorecard_validation_evidence(record)
                result["scorecard_validation_evidence"]["current_valid"] = True
            except SQLAlchemyError:
                raise
            except Exception as exc:
                result["scorecard_validation_evidence"]["current_valid"] = False
                result["scorecard_validation_evidence"]["current_error"] = str(exc)
        if result.get("calibration_evidence"):
            try:
                self._assert_calibration_evidence(record)
                result["calibration_evidence"]["current_valid"] = True
            except SQLAlchemyError:
                raise
            except Exception as exc:
                result["calibration_evidence"]["current_valid"] = False
                result["calibration_evidence"]["current_error"] = str(exc)
        return result


class ModelMonitoringRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def list_outcomes(self, template_key: str | None = None) -> list[dict]:
        statement = select(ModelOutcomeRecord).order_by(ModelOutcomeRecord.population_period, ModelOutcomeRecord.created_at, ModelOutcomeRecord.id)
        if template_key:
            statement = statement.where(ModelOutcomeRecord.template_key == template_key)
        return [_model_outcome_to_dict(record) for record in self.session.scalars(statement).all()]

    def create_outcome(self, payload: dict, actor: str) -> dict:
        existing = self.session.scalars(
            select(ModelOutcomeRecord).where(
                ModelOutcomeRecord.source == payload["source"],
                ModelOutcomeRecord.external_observation_id == payload["external_observation_id"],
            )
        ).first()
        if existing:
            if not _model_outcome_matches(existing, payload):
                raise ValueError("同一来源的观察编号已被不同结果占用")
            return {**_model_outcome_to_dict(existing), "idempotent": True}
        if _as_utc(payload["observation_end"]) <= _as_utc(payload["prediction_at"]):
            raise ValueError("观察截止时间必须晚于模型预测时间")
        if _as_utc(payload["observation_end"]) > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("观察截止时间不能晚于当前时间")
        record = ModelOutcomeRecord(
            id=str(uuid4()),
            external_observation_id=payload["external_observation_id"],
            source=payload["source"],
            template_key=payload["template_key"],
            model_version=payload["model_version"],
            counterparty_id=payload["counterparty_id"],
            population_period=payload["population_period"],
            predicted_score=Decimal(str(payload["predicted_score"])),
            predicted_pd=Decimal(str(payload["predicted_pd"])),
            observed_event=payload["observed_event"],
            prediction_at=_as_utc(payload["prediction_at"]),
            observation_end=_as_utc(payload["observation_end"]),
            evidence_reference=payload["evidence_reference"],
            created_by=actor,
        )
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("model_outcome", record.id, "model_outcome_ingested", actor, {"template_key": record.template_key, "model_version": record.model_version, "counterparty_id": record.counterparty_id, "population_period": record.population_period, "observed_event": record.observed_event, "source": record.source, "external_observation_id": record.external_observation_id})
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("观察结果写入发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return {**_model_outcome_to_dict(record), "idempotent": False}

    def list_outcome_imports(self, template_key: str | None = None, limit: int = 20) -> list[dict]:
        statement = select(ModelOutcomeImportRecord).order_by(ModelOutcomeImportRecord.created_at.desc(), ModelOutcomeImportRecord.id.desc())
        if template_key:
            statement = statement.where(ModelOutcomeImportRecord.template_key == template_key)
        return [_outcome_import_to_dict(record) for record in self.session.scalars(statement.limit(limit)).all()]

    def begin_outcome_import(self, payload: dict, actor: str) -> dict:
        existing = self.session.scalars(select(ModelOutcomeImportRecord).where(ModelOutcomeImportRecord.import_key == payload["import_key"])).first()
        if existing:
            if existing.payload_hash != payload["payload_hash"]:
                raise ValueError("结果导入任务编号已被不同数据占用")
            if existing.status == "failed":
                existing.status = "processing"
                existing.error_message = None
                existing.completed_at = None
                self.audit.append("model_outcome_import", existing.id, "outcome_import_retried", actor, {"import_key": existing.import_key})
                self.session.commit()
                self.session.refresh(existing)
            return {**_outcome_import_to_dict(existing), "idempotent": True}
        record = ModelOutcomeImportRecord(
            id=str(uuid4()), import_key=payload["import_key"], source=payload["source"], template_key=payload["template_key"],
            population_period=payload["population_period"], payload_hash=payload["payload_hash"], expected_count=payload["expected_count"],
            received_count=payload["received_count"], created_by=actor,
        )
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("model_outcome_import", record.id, "outcome_import_started", actor, {"import_key": record.import_key, "source": record.source, "template_key": record.template_key, "population_period": record.population_period, "expected_count": record.expected_count, "received_count": record.received_count})
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            concurrent = self.session.scalars(select(ModelOutcomeImportRecord).where(ModelOutcomeImportRecord.import_key == payload["import_key"])).first()
            if concurrent and concurrent.payload_hash == payload["payload_hash"]:
                return {**_outcome_import_to_dict(concurrent), "idempotent": True}
            raise ConcurrentUpdateError("结果导入任务创建发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return {**_outcome_import_to_dict(record), "idempotent": False}

    def complete_outcome_import(self, import_id: str, results: list[dict], actor: str) -> dict:
        record = self.session.get(ModelOutcomeImportRecord, import_id)
        if not record:
            raise LookupError("结果导入任务不存在")
        if record.status != "processing":
            return _outcome_import_to_dict(record)
        record.results_json = deepcopy(results)
        record.created_count = sum(item["status"] == "created" for item in results)
        record.idempotent_count = sum(item["status"] == "idempotent" for item in results)
        record.rejected_count = sum(item["status"] == "rejected" for item in results)
        count_matches = record.expected_count == record.received_count
        record.status = "completed" if count_matches and record.rejected_count == 0 else "completed_with_exceptions"
        record.completed_at = datetime.now(timezone.utc)
        try:
            self.session.flush()
            self.audit.append("model_outcome_import", record.id, "outcome_import_completed", actor, {"status": record.status, "expected_count": record.expected_count, "received_count": record.received_count, "created_count": record.created_count, "idempotent_count": record.idempotent_count, "rejected_count": record.rejected_count})
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("结果导入任务完成发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _outcome_import_to_dict(record)

    def fail_outcome_import(self, import_id: str, error_message: str, actor: str) -> dict:
        record = self.session.get(ModelOutcomeImportRecord, import_id)
        if not record:
            raise LookupError("结果导入任务不存在")
        record.status = "failed"
        record.error_message = error_message[:2000]
        record.completed_at = datetime.now(timezone.utc)
        self.audit.append("model_outcome_import", record.id, "outcome_import_failed", actor, {"error": record.error_message})
        self.session.commit()
        self.session.refresh(record)
        return _outcome_import_to_dict(record)

    def verify_outcome(self, outcome_id: str, expected_row_version: int, decision: str, note: str, actor: str) -> dict:
        record = self.session.get(ModelOutcomeRecord, outcome_id)
        if not record:
            raise LookupError("结果观察记录不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("结果观察记录已被更新，请刷新后重试")
        if record.verification_status != "pending_verification":
            raise ValueError("只有待核验的结果观察记录可以执行核验")
        if record.created_by == actor:
            raise PermissionError("结果录入人与证据核验人必须分离")
        record.verification_status = "verified" if decision == "verify" else "rejected"
        record.verified_by = actor
        record.verified_at = datetime.now(timezone.utc)
        record.verification_note = note
        try:
            self.session.flush()
            self.audit.append("model_outcome", record.id, "model_outcome_verified" if decision == "verify" else "model_outcome_rejected", actor, {"decision": decision, "note": note})
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("结果观察核验发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _model_outcome_to_dict(record)

    def list_issues(self, template_key: str | None = None) -> list[dict]:
        statement = select(ModelMonitoringIssueRecord).order_by(ModelMonitoringIssueRecord.created_at.desc(), ModelMonitoringIssueRecord.id.desc())
        if template_key:
            statement = statement.where(ModelMonitoringIssueRecord.template_key == template_key)
        return [_monitoring_issue_to_dict(record) for record in self.session.scalars(statement).all()]

    def list_runs(self, template_key: str | None = None, limit: int = 20) -> list[dict]:
        statement = select(ModelMonitoringRunRecord).order_by(ModelMonitoringRunRecord.created_at.desc(), ModelMonitoringRunRecord.id.desc())
        if template_key:
            statement = statement.where(ModelMonitoringRunRecord.template_key == template_key)
        return [_monitoring_run_to_dict(record) for record in self.session.scalars(statement.limit(limit)).all()]

    def get_run_by_key(self, run_key: str) -> dict | None:
        record = self.session.scalars(select(ModelMonitoringRunRecord).where(ModelMonitoringRunRecord.run_key == run_key)).first()
        return _monitoring_run_to_dict(record) if record else None

    def list_schedules(self, template_key: str | None = None) -> list[dict]:
        statement = select(ModelMonitoringScheduleRecord).order_by(ModelMonitoringScheduleRecord.template_key, ModelMonitoringScheduleRecord.created_at)
        if template_key:
            statement = statement.where(ModelMonitoringScheduleRecord.template_key == template_key)
        return [_monitoring_schedule_to_dict(record) for record in self.session.scalars(statement).all()]

    def list_due_schedules(self, as_of: datetime) -> list[dict]:
        statement = select(ModelMonitoringScheduleRecord).where(ModelMonitoringScheduleRecord.enabled.is_(True), ModelMonitoringScheduleRecord.next_run_at <= _as_utc(as_of)).order_by(ModelMonitoringScheduleRecord.next_run_at, ModelMonitoringScheduleRecord.id)
        return [_monitoring_schedule_to_dict(record) for record in self.session.scalars(statement).all()]

    def create_schedule(self, payload: dict, actor: str) -> dict:
        record = ModelMonitoringScheduleRecord(
            id=str(uuid4()), template_key=payload["template_key"], cadence=payload["cadence"], timezone_name=payload["timezone_name"],
            enabled=payload["enabled"], next_run_at=_as_utc(payload["next_run_at"]), created_by=actor, updated_by=actor,
        )
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("model_monitoring_schedule", record.id, "monitoring_schedule_created", actor, {"template_key": record.template_key, "cadence": record.cadence, "timezone_name": record.timezone_name, "enabled": record.enabled, "next_run_at": record.next_run_at.isoformat()})
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ValueError("该模型模板已存在监控计划") from exc
        self.session.refresh(record)
        return _monitoring_schedule_to_dict(record)

    def update_schedule(self, schedule_id: str, expected_row_version: int, payload: dict, actor: str) -> dict:
        record = self.session.get(ModelMonitoringScheduleRecord, schedule_id)
        if not record:
            raise LookupError("模型监控计划不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("模型监控计划已被更新，请刷新后重试")
        record.cadence = payload["cadence"]
        record.timezone_name = payload["timezone_name"]
        record.enabled = payload["enabled"]
        record.next_run_at = _as_utc(payload["next_run_at"])
        record.updated_by = actor
        try:
            self.session.flush()
            self.audit.append("model_monitoring_schedule", record.id, "monitoring_schedule_updated", actor, {"cadence": record.cadence, "timezone_name": record.timezone_name, "enabled": record.enabled, "next_run_at": record.next_run_at.isoformat()})
            self.session.commit()
        except StaleDataError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("模型监控计划已被其他用户更新，请刷新后重试") from exc
        self.session.refresh(record)
        return _monitoring_schedule_to_dict(record)

    def record_schedule_execution(self, schedule_id: str, expected_row_version: int, scheduled_for: datetime, as_of: datetime, run_id: str | None, status: str, error_message: str | None, actor: str) -> dict:
        record = self.session.get(ModelMonitoringScheduleRecord, schedule_id)
        if not record:
            raise LookupError("模型监控计划不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("模型监控计划已被更新，请刷新后重试")
        record.last_scheduled_for = _as_utc(scheduled_for)
        record.last_run_at = datetime.now(timezone.utc)
        record.last_run_id = run_id
        record.last_status = status
        record.last_error = error_message[:2000] if error_message else None
        if status == "completed":
            next_run = _advance_schedule_at(_as_utc(scheduled_for), record.cadence)
            while next_run <= _as_utc(as_of):
                next_run = _advance_schedule_at(next_run, record.cadence)
            record.next_run_at = next_run
        else:
            record.next_run_at = _as_utc(scheduled_for)
        record.updated_by = actor
        try:
            self.session.flush()
            self.audit.append("model_monitoring_schedule", record.id, "monitoring_schedule_executed", actor, {"scheduled_for": record.last_scheduled_for.isoformat(), "run_id": run_id, "status": status, "next_run_at": record.next_run_at.isoformat(), "error": record.last_error})
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("模型监控计划执行状态更新发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _monitoring_schedule_to_dict(record)

    def begin_run(self, payload: dict, actor: str) -> dict:
        existing = self.session.scalars(select(ModelMonitoringRunRecord).where(ModelMonitoringRunRecord.run_key == payload["run_key"])).first()
        if existing:
            expected = (payload["template_key"], payload["as_of_period"], payload["trigger_type"])
            actual = (existing.template_key, existing.as_of_period, existing.trigger_type)
            if expected != actual:
                raise ValueError("监控运行键已被不同批次占用")
            if existing.status == "failed":
                existing.status = "running"
                existing.error_message = None
                existing.monitoring_json = {}
                existing.issue_ids = []
                existing.actor = actor
                existing.started_at = datetime.now(timezone.utc)
                existing.completed_at = None
                self.audit.append("model_monitoring_run", existing.id, "monitoring_run_retried", actor, {"run_key": existing.run_key, "template_key": existing.template_key, "as_of_period": existing.as_of_period})
                self.session.commit()
                self.session.refresh(existing)
                return {**_monitoring_run_to_dict(existing), "idempotent": False}
            return {**_monitoring_run_to_dict(existing), "idempotent": True}
        record = ModelMonitoringRunRecord(
            id=str(uuid4()), run_key=payload["run_key"], template_key=payload["template_key"], model_version=payload["model_version"],
            as_of_period=payload["as_of_period"], trigger_type=payload["trigger_type"], status="running",
            effective_source=payload["effective_source"], evidence_level=payload["evidence_level"], dataset_id=payload["dataset_id"],
            readiness_json=deepcopy(payload["readiness"]), monitoring_json={}, issue_ids=[], actor=actor,
        )
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("model_monitoring_run", record.id, "monitoring_run_started", actor, {"run_key": record.run_key, "template_key": record.template_key, "as_of_period": record.as_of_period, "trigger_type": record.trigger_type, "effective_source": record.effective_source})
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            concurrent = self.session.scalars(select(ModelMonitoringRunRecord).where(ModelMonitoringRunRecord.run_key == payload["run_key"])).first()
            if concurrent and (concurrent.template_key, concurrent.as_of_period, concurrent.trigger_type) == (payload["template_key"], payload["as_of_period"], payload["trigger_type"]):
                return {**_monitoring_run_to_dict(concurrent), "idempotent": True}
            raise ConcurrentUpdateError("监控运行批次创建发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return {**_monitoring_run_to_dict(record), "idempotent": False}

    def complete_run(self, run_id: str, monitoring: dict, issues: list[dict], actor: str) -> dict:
        record = self.session.get(ModelMonitoringRunRecord, run_id)
        if not record:
            raise LookupError("监控运行批次不存在")
        if record.status != "running":
            return _monitoring_run_to_dict(record)
        record.status = "completed"
        record.monitoring_json = deepcopy(monitoring)
        record.issue_ids = [issue["id"] for issue in issues]
        record.completed_at = datetime.now(timezone.utc)
        for issue in issues:
            for recipient_role in ("model_admin", "risk_manager"):
                dedup_key = f"{record.id}:{issue['id']}:{recipient_role}"
                self.session.add(
                    ModelGovernanceNotificationRecord(
                        id=str(uuid4()), monitoring_run_id=record.id, monitoring_issue_id=issue["id"], template_key=record.template_key,
                        recipient_role=recipient_role, severity=issue["severity"], title=f"{record.template_key} · {issue['title']}",
                        message=f"监控批次 {record.as_of_period} 检出 {issue['metric_label']}，当前状态：{issue['status']}。",
                        dedup_key=dedup_key,
                    )
                )
        try:
            self.session.flush()
            self.audit.append("model_monitoring_run", record.id, "monitoring_run_completed", actor, {"issue_ids": record.issue_ids, "issue_count": len(issues), "evidence_level": record.evidence_level, "dataset_id": record.dataset_id})
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("监控运行批次完成发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _monitoring_run_to_dict(record)

    def fail_run(self, run_id: str, error_message: str, actor: str) -> dict:
        record = self.session.get(ModelMonitoringRunRecord, run_id)
        if not record:
            raise LookupError("监控运行批次不存在")
        record.status = "failed"
        record.error_message = error_message[:2000]
        record.completed_at = datetime.now(timezone.utc)
        self.audit.append("model_monitoring_run", record.id, "monitoring_run_failed", actor, {"error": record.error_message})
        self.session.commit()
        self.session.refresh(record)
        return _monitoring_run_to_dict(record)

    def list_governance_notifications(self, roles: tuple[str, ...], unread_only: bool = False) -> list[dict]:
        statement = select(ModelGovernanceNotificationRecord).order_by(ModelGovernanceNotificationRecord.created_at.desc(), ModelGovernanceNotificationRecord.id.desc())
        if "admin" not in roles:
            statement = statement.where(ModelGovernanceNotificationRecord.recipient_role.in_(roles))
        if unread_only:
            statement = statement.where(ModelGovernanceNotificationRecord.status == "unread")
        return [_governance_notification_to_dict(record) for record in self.session.scalars(statement).all()]

    def read_governance_notification(self, notification_id: str, roles: tuple[str, ...], actor: str) -> dict:
        record = self.session.get(ModelGovernanceNotificationRecord, notification_id)
        if not record:
            raise LookupError("模型治理通知不存在")
        if "admin" not in roles and record.recipient_role not in roles:
            raise PermissionError("无权读取其他角色的模型治理通知")
        if record.status == "unread":
            record.status = "read"
            record.read_at = datetime.now(timezone.utc)
            record.read_by = actor
            self.audit.append("model_governance_notification", record.id, "governance_notification_read", actor, {"monitoring_run_id": record.monitoring_run_id, "monitoring_issue_id": record.monitoring_issue_id})
            self.session.commit()
            self.session.refresh(record)
        return _governance_notification_to_dict(record)

    def link_issue_change(self, issue_id: str, expected_row_version: int, change_id: str, actor: str) -> dict:
        issue = self._get_versioned_issue(issue_id, expected_row_version)
        change = self.session.get(ModelChangeRecord, change_id)
        if not change or change.entity_type != "model":
            raise LookupError("模型变更单不存在")
        if change.template_key != issue.template_key:
            raise ValueError("监控问题与模型变更单模板不一致")
        if change.status != "draft":
            raise ValueError("只能关联草稿状态的模型变更单")
        issue.linked_change_id = change.id
        return self._commit_issue(issue, "monitoring_issue_linked_to_change", actor, {"change_id": change.id, "candidate_version": change.candidate_version})

    def sync_issues(self, template_key: str, model_version: str, monitoring: dict, actor: str) -> list[dict]:
        dataset = monitoring.get("dataset") or {}
        dataset_id = str(dataset.get("dataset_id") or f"missing-{template_key}")
        evidence_level = str(dataset.get("evidence_level") or "none")
        if evidence_level == "observed_outcome":
            readiness_issues = self.session.scalars(
                select(ModelMonitoringIssueRecord).where(
                    ModelMonitoringIssueRecord.template_key == template_key,
                    ModelMonitoringIssueRecord.metric_key == "data_readiness",
                    ModelMonitoringIssueRecord.status != "closed",
                )
            ).all()
            for readiness_issue in readiness_issues:
                readiness_issue.status = "closed"
                readiness_issue.closed_at = datetime.now(timezone.utc)
                readiness_issue.revalidated_by = actor
                readiness_issue.revalidation_conclusion = "真实观察样本已达到正式回溯最低门槛"
                self.audit.append("model_monitoring_issue", readiness_issue.id, "monitoring_data_readiness_satisfied", actor, {"dataset_id": dataset_id, "evidence_level": evidence_level})
        candidates = [metric for metric in monitoring.get("performance_metrics", []) if metric.get("status") in {"warn", "fail"}]
        if evidence_level != "observed_outcome":
            candidates.append({"key": "data_readiness", "label": "真实结果数据完备性", "value": None, "status": "warn", "description": "当前监控仍依赖代理数据或缺少跨期真实观察结果"})
        created_or_open = []
        for metric in candidates:
            dedup_key = f"{template_key}:{dataset_id}:{metric['key']}"
            record = self.session.scalars(select(ModelMonitoringIssueRecord).where(ModelMonitoringIssueRecord.dedup_key == dedup_key)).first()
            if record and record.status == "closed":
                record.status = "open"
                record.closed_at = None
                record.revalidation_conclusion = None
                record.revalidated_by = None
                self.audit.append("model_monitoring_issue", record.id, "monitoring_issue_reopened", actor, {"metric_key": metric["key"], "metric_status": metric["status"], "metric_value": metric.get("value")})
            if not record:
                severity = "critical" if metric["status"] == "fail" else "warning"
                record = ModelMonitoringIssueRecord(
                    id=str(uuid4()), template_key=template_key, model_version=model_version, dataset_id=dataset_id,
                    evidence_level=evidence_level, metric_key=metric["key"], metric_label=metric["label"],
                    metric_value=Decimal(str(metric["value"])) if metric.get("value") is not None else None,
                    metric_status=metric["status"], severity=severity,
                    title=f"{metric['label']}需要治理", description=metric.get("description") or "监控指标未达到治理阈值",
                    dedup_key=dedup_key, created_by=actor,
                )
                self.session.add(record)
                self.session.flush()
                self.audit.append("model_monitoring_issue", record.id, "monitoring_issue_opened", actor, {"template_key": template_key, "dataset_id": dataset_id, "evidence_level": evidence_level, "metric_key": metric["key"], "metric_status": metric["status"], "metric_value": metric.get("value")})
            created_or_open.append(record)
        try:
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("监控问题生成发生并发冲突，请刷新后重试") from exc
        return [_monitoring_issue_to_dict(record) for record in created_or_open]

    def start_remediation(self, issue_id: str, expected_row_version: int, owner: str, plan: str, due_days: int, actor: str) -> dict:
        record = self._get_versioned_issue(issue_id, expected_row_version)
        if record.status not in {"open", "in_remediation"}:
            raise ValueError("只有待处理或整改中的问题可以制定整改计划")
        record.owner = owner
        record.remediation_plan = plan
        record.remediated_by = actor
        record.due_at = datetime.now(timezone.utc) + timedelta(days=due_days)
        record.status = "in_remediation"
        return self._commit_issue(record, "monitoring_remediation_started", actor, {"owner": owner, "plan": plan, "due_days": due_days})

    def submit_revalidation(self, issue_id: str, expected_row_version: int, result: str, actor: str) -> dict:
        record = self._get_versioned_issue(issue_id, expected_row_version)
        if record.status != "in_remediation":
            raise ValueError("只有整改中的问题可以提交复验")
        record.remediation_result = result
        record.remediated_by = actor
        record.status = "pending_revalidation"
        return self._commit_issue(record, "monitoring_revalidation_submitted", actor, {"result": result})

    def review_revalidation(self, issue_id: str, expected_row_version: int, decision: str, conclusion: str, actor: str) -> dict:
        record = self._get_versioned_issue(issue_id, expected_row_version)
        if record.status != "pending_revalidation":
            raise ValueError("只有待复验问题可以进行复核")
        if record.remediated_by == actor:
            raise PermissionError("整改执行人与复验审核人必须分离")
        record.revalidation_conclusion = conclusion
        record.revalidated_by = actor
        record.status = "closed" if decision == "pass" else "in_remediation"
        record.closed_at = datetime.now(timezone.utc) if decision == "pass" else None
        return self._commit_issue(record, "monitoring_revalidation_passed" if decision == "pass" else "monitoring_revalidation_failed", actor, {"decision": decision, "conclusion": conclusion})

    def _get_versioned_issue(self, issue_id: str, expected_row_version: int) -> ModelMonitoringIssueRecord:
        record = self.session.get(ModelMonitoringIssueRecord, issue_id)
        if not record:
            raise LookupError("监控问题不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("监控问题已被更新，请刷新后重试")
        return record

    def _commit_issue(self, record: ModelMonitoringIssueRecord, event_type: str, actor: str, payload: dict) -> dict:
        try:
            self.session.flush()
            self.audit.append("model_monitoring_issue", record.id, event_type, actor, payload)
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("监控问题更新发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return _monitoring_issue_to_dict(record)

class ModelGovernanceRepository(_ModelGovernanceRepositoryBase):
    def update_change(self, change_id: str, expected_row_version: int, payload: dict, actor_subject: str, actor_name: str, allow_admin: bool = False) -> dict:
        record = self.session.get(ModelChangeRecord, change_id)
        if not record or record.entity_type != "model":
            raise LookupError("模型变更单不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"模型变更单版本已变化，当前版本为 {record.row_version}")
        if record.status != "draft":
            raise ValueError("只有草稿状态可以修改")
        if record.created_by != actor_subject and not allow_admin:
            raise PermissionError("只有变更单创建人可以修改草稿")
        self._assert_model_configuration(payload["config"], payload["validation"])
        replace_asset_config(record, payload["config"])
        record.validation_json = deepcopy(payload["validation"])
        record.impact_json = deepcopy(payload["impact"])
        record.comparison_evidence_json = {}
        record.supervised_validation_evidence_json = {}
        record.supervised_validation_binding_hash = None
        scorecard_evidence = deepcopy(payload.get("scorecard_validation_evidence") or {})
        record.scorecard_validation_run_id = scorecard_evidence.get("validation_run_id")
        record.scorecard_validation_evidence_json = scorecard_evidence
        record.scorecard_validation_binding_hash = content_hash(scorecard_evidence) if scorecard_evidence else None
        record.calibration_snapshot_id = None
        record.calibration_evidence_json = {}
        record.calibration_evidence_binding_hash = None
        record.change_reason = payload["change_reason"]
        return self._commit_change(record, "model_change_updated", actor_name, {"candidate_version": record.candidate_version, "config_hash": record.validation_json["config_hash"]})

    @model_governance_command
    def submit_change(self, change_id: str, expected_row_version: int, actor_subject: str, actor_name: str, allow_admin: bool = False) -> dict:
        from backend.model_evidence_locks import lock_model_change
        record = lock_model_change(self.session, change_id)
        if not record or record.entity_type != "model":
            raise LookupError("模型变更单不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"模型变更单版本已变化，当前版本为 {record.row_version}")
        if record.status != "draft":
            raise ValueError("只有草稿状态可以提交审核")
        if record.created_by != actor_subject and not allow_admin:
            raise PermissionError("只有变更单创建人可以提交审核")
        if not record.validation_json.get("valid"):
            raise ValueError("配置校验未通过，不能提交审核")
        self._assert_model_configuration(record.config_json, record.validation_json)
        model_risk = record.validation_json.get("model_risk")
        if not model_risk:
            raise ValueError("缺少模型验证快照，请重新保存治理草稿")
        if not model_risk.get("release_gate", {}).get("passed"):
            raise ValueError(f"模型验证发布门槛未通过：{model_risk['release_gate'].get('summary', '请补充验证样本')}")
        self._assert_scorecard_validation_evidence(record)
        self._assert_comparison_evidence(record)
        self._assert_calibration_evidence(record)
        supervised_evidence = self._assert_supervised_validation_evidence(record)
        record.status = "pending_review"
        record.submitted_at = datetime.now(timezone.utc)
        return self._commit_change(record, "model_change_submitted", actor_name, {"candidate_version": record.candidate_version})

    @model_governance_command
    def review_change(self, change_id: str, expected_row_version: int, decision: str, comment: str, reviewer_subject: str, reviewer_name: str, demo_repository: DemoRepository) -> dict:
        from backend.model_evidence_locks import lock_model_change
        record = lock_model_change(self.session, change_id)
        if not record or record.entity_type != "model":
            raise LookupError("模型变更单不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"模型变更单版本已变化，当前版本为 {record.row_version}")
        if record.status != "pending_review":
            raise ValueError("只有待审核状态可以执行评审")
        if record.created_by == reviewer_subject:
            raise PermissionError("模型制作者不能审批自己创建的变更单")
        if decision != "reject":
            self._assert_model_configuration(record.config_json, record.validation_json)
        now = datetime.now(timezone.utc)
        record.reviewed_by = reviewer_subject
        record.reviewed_by_name = reviewer_name
        record.reviewed_at = now
        record.review_comment = comment
        if decision == "reject":
            record.status = "rejected"
            return self._commit_change(record, "model_change_rejected", reviewer_name, {"comment": comment})

        model_risk = record.validation_json.get("model_risk")
        if not model_risk:
            raise ValueError("缺少模型验证快照，请退回并重新保存治理草稿")
        if not model_risk.get("release_gate", {}).get("passed"):
            raise ValueError(f"模型验证发布门槛未通过：{model_risk['release_gate'].get('summary', '请补充验证样本')}")
        self._assert_scorecard_validation_evidence(record)
        self._assert_comparison_evidence(record)
        self._assert_calibration_evidence(record)
        supervised_evidence = self._assert_supervised_validation_evidence(record)

        current = self.get_config(demo_repository, record.template_key)
        if not current or current.get("version") != record.base_version:
            raise ConcurrentUpdateError("生效模型已变化，请基于最新版本重新创建变更单")
        active = self.session.scalars(select(ModelReleaseRecord).where(ModelReleaseRecord.template_key == record.template_key, ModelReleaseRecord.is_active.is_(True))).first()
        if active:
            active.is_active = False
            try:
                self.session.flush()
            except (IntegrityError, StaleDataError) as exc:
                self.session.rollback()
                raise ConcurrentUpdateError("模型发布发生并发冲突，请刷新后重试") from exc
        else:
            baseline = demo_repository.get_template(record.template_key)
            existing_baseline = self.session.scalars(select(ModelReleaseRecord).where(ModelReleaseRecord.template_key == record.template_key, ModelReleaseRecord.model_version == baseline["version"])).first()
            if not existing_baseline:
                self.session.add(ModelReleaseRecord(id=str(uuid4()), template_key=record.template_key, model_version=baseline["version"], config_json=deepcopy(baseline), config_hash=content_hash(baseline), source_change_id=None, is_active=False, published_by="system-baseline"))
        release = ModelReleaseRecord(
            id=str(uuid4()),
            template_key=record.template_key,
            model_version=record.candidate_version,
            config_json=deepcopy(record.config_json),
            config_hash=record.validation_json["config_hash"],
            source_change_id=record.id,
            is_active=True,
            published_by=reviewer_name,
            published_at=now,
        )
        self.session.add(release)
        record.status = "published"
        record.published_at = now
        if supervised_evidence:
            supervised_evidence["release_approval"] = {
                "status": "approved", "approved_by": reviewer_subject, "approved_by_name": reviewer_name,
                "approved_at": now.isoformat(), "comment": comment,
            }
            record.supervised_validation_evidence_json = supervised_evidence
            record.supervised_validation_binding_hash = content_hash(supervised_evidence)
        try:
            self.audit.append("model_change", record.id, "model_change_published", reviewer_name, {"release_id": release.id, "model_version": release.model_version, "comment": comment, "config_hash": release.config_hash})
            result = self._change_to_dict(record)
            result["release_id"] = release.id
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("模型发布发生并发冲突，请刷新后重试") from exc
        return result

    @model_governance_command
    def review_supervised_validation(
        self, change_id: str, payload: dict, reviewer_subject: str, reviewer_name: str, tenant_id: str | None = None,
    ) -> dict:
        from backend.model_evidence_locks import lock_model_change, lock_validation_attachments
        record = lock_model_change(self.session, change_id)
        if not record or record.entity_type != "model":
            raise LookupError("模型变更单不存在")
        if record.row_version != payload["expected_row_version"]:
            raise ConcurrentUpdateError(f"模型变更单版本已变化，当前版本为 {record.row_version}")
        if record.status != "draft":
            raise ValueError("只有模型变更草稿可以提交独立验证意见")
        if record.created_by == reviewer_subject:
            raise PermissionError("模型制作者不能审批自己创建的监督验证意见")
        evidence = deepcopy(record.supervised_validation_evidence_json or {})
        if not evidence:
            raise ValueError("模型变更单没有绑定监督验证证据")
        if tenant_id is not None and evidence.get("tenant_id") != tenant_id:
            raise LookupError("当前租户下不存在该监督模型变更单")
        if record.supervised_validation_binding_hash != payload["expected_binding_hash"] or content_hash(evidence) != record.supervised_validation_binding_hash:
            raise ConcurrentUpdateError("监督验证证据哈希已变化，请刷新后重试")
        independent = evidence.get("independent_validation") or {}
        if independent.get("status") not in {"pending", "rejected"}:
            raise ValueError("监督验证意见已经完成，不能重复复核")
        attachments = payload.get("attachments") or []
        from backend.supervised_validation_attachment_repository import ValidationAttachmentError
        try:
            locked = lock_validation_attachments(self.session, evidence["tenant_id"], record.id,
                [item.get("attachment_id", "") for item in attachments])
        except ValueError as exc:
            raise ValidationAttachmentError("验证附件不存在或不属于当前租户和变更单", 404) from exc
        for item in attachments:
            attachment = locked[item["attachment_id"]]
            if attachment.status != "active" or attachment.sha256 != item.get("sha256"):
                raise ValidationAttachmentError("监督验证附件已撤销或哈希不匹配", 409)
        now = datetime.now(timezone.utc)
        evidence["report_template_version"] = payload["report_template_version"]
        evidence["independent_validation"] = {
            "status": "approved" if payload["decision"] == "approve" else "rejected",
            "risk_level": payload["risk_level"], "opinion": payload["opinion"],
            "reviewed_by": reviewer_subject, "reviewed_by_name": reviewer_name,
            "reviewed_at": now.isoformat(), "attachments": deepcopy(payload.get("attachments") or []),
        }
        evidence["release_approval"] = {"status": "pending" if payload["decision"] == "approve" else "blocked"}
        record.supervised_validation_evidence_json = evidence
        record.supervised_validation_binding_hash = content_hash(evidence)
        return self._commit_change(record, "supervised_validation_approved" if payload["decision"] == "approve" else "supervised_validation_rejected", reviewer_name, {
            "decision": payload["decision"], "risk_level": payload["risk_level"],
            "supervised_validation_binding_hash": record.supervised_validation_binding_hash,
        })

    def _assert_supervised_validation_evidence(self, record: ModelChangeRecord) -> dict | None:
        evidence = deepcopy(record.supervised_validation_evidence_json or {})
        if not evidence:
            return None
        if not record.supervised_validation_binding_hash or content_hash(evidence) != record.supervised_validation_binding_hash:
            raise ValueError("监督验证证据完整性校验失败，请重新绑定不可变报告")
        if evidence.get("evidence_level") != "supervised":
            raise ValueError("只有完整监督证据可以进入模型发布链")
        if (evidence.get("independent_validation") or {}).get("status") != "approved":
            raise ValueError("缺少独立验证意见，不能提交或发布模型")
        issuance = self.session.scalar(select(ModelValidationReportIssuanceRecord).where(
            ModelValidationReportIssuanceRecord.tenant_id == evidence.get("tenant_id"),
            ModelValidationReportIssuanceRecord.model_change_id == record.id,
            ModelValidationReportIssuanceRecord.report_hash == evidence.get("report_hash"),
            ModelValidationReportIssuanceRecord.evidence_binding_hash == record.supervised_validation_binding_hash,
            ModelValidationReportIssuanceRecord.revoked_at.is_(None),
        ).with_for_update().execution_options(populate_existing=True))
        if not issuance:
            raise ValueError("监督验证报告尚未完成可信签发，不能提交或发布模型")
        issued_at = issuance.issued_at.replace(tzinfo=timezone.utc) if issuance.issued_at.tzinfo is None else issuance.issued_at.astimezone(timezone.utc)
        signature_body = {
            "id": issuance.id, "package_hash": issuance.package_hash,
            "signature_algorithm": issuance.signature_algorithm,
            "issued_by": issuance.issued_by, "issued_by_name": issuance.issued_by_name,
            "issued_at": issued_at.isoformat(), "supersedes_issuance_id": issuance.supersedes_issuance_id,
            "reissue_reason": issuance.reissue_reason,
        }
        if issuance.signing_key_id:
            signature_body["signing_key_id"] = issuance.signing_key_id
        from backend.model_validation_signing import verify_signature
        if content_hash(issuance.package_json) != issuance.package_hash or not verify_signature(
            issuance.signature_algorithm, signature_body, issuance.signature, issuance.signing_public_key,
        ):
            raise ValueError("监督验证报告签发登记完整性校验失败")
        from backend.model_evidence_locks import lock_validation_attachments
        frozen_attachments = (issuance.package_json or {}).get("attachments", [])
        locked = lock_validation_attachments(self.session, evidence["tenant_id"], record.id,
            [item.get("attachment_id", "") for item in frozen_attachments])
        for item in frozen_attachments:
            attachment = locked[item["attachment_id"]]
            if (attachment is None or attachment.status != "active" or attachment.scan_status != "passed"
                    or attachment.sha256 != item.get("sha256") or attachment.size_bytes != item.get("size_bytes")
                    or attachment.original_name != item.get("name") or attachment.content_type != item.get("content_type")
                    or ("object_version_id" in item and attachment.object_version_id != item["object_version_id"])):
                raise ValueError("签发包的附件版本、扫描或有效状态已变化，请重新核验和签发")
        from backend.model_risk_policy_repository import ModelRiskPolicyError, ModelRiskPolicyRepository
        try:
            risk_governance = ModelRiskPolicyRepository(self.session)
            risk_policy = risk_governance.current_catalog(evidence["tenant_id"])
            risk_acceptance = risk_governance.current_acceptance_snapshot(evidence["tenant_id"], record.id, required=True)
        except ModelRiskPolicyError as exc:
            raise ValueError(exc.message) from exc
        if risk_policy["source"] == "tenant_policy":
            frozen_risk = (issuance.package_json or {}).get("risk_classification") or {}
            frozen_acceptance = frozen_risk.get("risk_acceptance") or {}
            if (
                frozen_risk.get("policy_id") != (risk_policy.get("policy") or {}).get("id")
                or frozen_risk.get("catalog_hash") != risk_policy["config_hash"]
                or frozen_acceptance.get("id") != (risk_acceptance or {}).get("id")
            ):
                raise ValueError("监督验证报告未冻结当前模型风险政策与接受结论，请重新签发")
        return evidence

    def run_and_bind_comparison_evidence(
        self, change_id: str, expected_row_version: int, payload: dict,
        tenant_id: str, demo_repository: DemoRepository, actor_subject: str, actor_name: str,
        allow_admin: bool = False,
    ) -> dict:
        record = self.session.get(ModelChangeRecord, change_id)
        if not record or record.entity_type != "model":
            raise LookupError("模型变更单不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"模型变更单版本已变化，当前版本为 {record.row_version}")
        if record.status != "draft":
            raise ValueError("只有草稿状态可以运行并绑定比较证据")
        if record.created_by != actor_subject and not allow_admin:
            raise PermissionError("只有变更单创建人可以绑定比较证据")
        comparison_payload = {
            key: deepcopy(value)
            for key, value in payload.items()
            if key not in {"expected_row_version", "evidence_valid_days"}
        }
        comparison_payload.update({
            "champion_model_key": record.template_key,
            "challenger_model_key": record.template_key,
            "challenger_change_id": record.id,
        })
        comparison = RuleCenterReplayComparisonRepository(self.session).run(
            tenant_id, comparison_payload, demo_repository, self, actor_subject, actor_name
        )
        self.session.refresh(record)
        if record.row_version != expected_row_version or record.status != "draft":
            raise ConcurrentUpdateError("比较运行期间模型变更单已变化，请重新运行")
        valid_until = date.today() + timedelta(days=payload["evidence_valid_days"])
        binding = {
            "tenant_id": tenant_id,
            "comparison_run_id": comparison["id"],
            "comparison_evidence_hash": comparison["evidence_hash"],
            "dataset_snapshot_id": comparison["dataset_snapshot_id"],
            "dataset_snapshot_hash": comparison["dataset_snapshot_hash"],
            "champion_model_key": comparison["champion_model_key"],
            "champion_model_version": comparison["champion_model_version"],
            "challenger_model_key": comparison["challenger_model_key"],
            "challenger_model_version": comparison["challenger_model_version"],
            "challenger_config_hash": comparison["challenger_config_hash"],
            "gate": deepcopy(comparison["gate"]),
            "effective_status": comparison["effective_status"],
            "evidence_level": comparison["evidence_level"],
            "assets_hash": comparison["assets_hash"],
            "valid_until": valid_until.isoformat(),
            "bound_at": datetime.now(timezone.utc).isoformat(),
            "bound_by": actor_subject,
            "bound_by_name": actor_name,
        }
        binding["binding_hash"] = content_hash(binding)
        record.comparison_evidence_json = binding
        return self._commit_change(
            record, "model_change_comparison_evidence_bound", actor_name,
            {"comparison_run_id": comparison["id"], "evidence_hash": comparison["evidence_hash"], "binding_hash": binding["binding_hash"], "valid_until": binding["valid_until"]},
        )

    def _assert_comparison_evidence(self, record: ModelChangeRecord) -> dict:
        binding = deepcopy(record.comparison_evidence_json or {})
        if not binding:
            raise ValueError("缺少 Champion/Challenger 比较证据，请先运行候选比较")
        binding_hash = binding.pop("binding_hash", None)
        if not binding_hash or content_hash(binding) != binding_hash:
            raise ValueError("模型变更单比较证据绑定哈希不一致")
        try:
            valid_until = date.fromisoformat(str(binding["valid_until"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("模型变更单比较证据有效期无效") from exc
        if valid_until < date.today():
            raise ValueError("模型变更单比较证据已过期，请重新运行")
        comparison_repository = RuleCenterReplayComparisonRepository(self.session)
        tenant_id = str(binding.get("tenant_id") or "")
        if not tenant_id:
            raise ValueError("模型变更单比较证据缺少租户归属")
        comparison_record = comparison_repository._verified_comparison(
            tenant_id, str(binding.get("comparison_run_id") or "")
        )
        comparison = comparison_repository._to_dict(comparison_record)
        candidate_hash = content_hash(record.config_json)
        expected = {
            "comparison_evidence_hash": comparison_record.evidence_hash,
            "dataset_snapshot_id": comparison_record.dataset_snapshot_id,
            "dataset_snapshot_hash": comparison_record.dataset_snapshot_hash,
            "champion_model_key": record.template_key,
            "champion_model_version": record.base_version,
            "challenger_model_key": record.template_key,
            "challenger_model_version": record.candidate_version,
            "challenger_config_hash": candidate_hash,
            "assets_hash": comparison_record.assets_hash,
        }
        for key, expected_value in expected.items():
            if binding.get(key) != expected_value:
                raise ValueError(f"模型变更单比较证据与当前候选不一致：{key}")
        if comparison_record.challenger_change_id != record.id:
            raise ValueError("比较证据未绑定当前模型变更单")
        if comparison_record.challenger_config_hash != candidate_hash:
            raise ValueError("比较运行中的 Challenger 配置哈希已失效")
        if comparison["effective_status"] not in {"passed", "exception_approved"}:
            raise ValueError(f"Champion/Challenger 比较证据不可发布：{comparison['gate']['summary']}")
        return comparison

    def _assert_scorecard_validation_evidence(self, record: ModelChangeRecord) -> dict | None:
        scorecard_binding = record.config_json.get("scorecard_binding")
        evidence = deepcopy(record.scorecard_validation_evidence_json or {})
        if not scorecard_binding:
            if record.scorecard_validation_run_id or evidence or record.scorecard_validation_binding_hash:
                raise ValueError("未绑定评分卡的模型候选不能携带评分卡开发验证证据")
            return None
        if not evidence or not record.scorecard_validation_run_id:
            raise ValueError("缺少已批准的评分卡开发验证证据")
        if not record.scorecard_validation_binding_hash or content_hash(evidence) != record.scorecard_validation_binding_hash:
            raise ValueError("评分卡开发验证证据绑定哈希不一致")
        if evidence.get("validation_run_id") != record.scorecard_validation_run_id:
            raise ValueError("评分卡开发验证运行引用不一致")
        from backend.scorecard_repository import ScorecardRepository

        tenant_id = str(evidence.get("tenant_id") or "")
        if not tenant_id:
            raise ValueError("评分卡开发验证证据缺少租户归属")
        current = ScorecardRepository(self.session).approved_validation_evidence(
            tenant_id, record.scorecard_validation_run_id, scorecard_binding
        )
        for key, expected in current.items():
            if evidence.get(key) != expected:
                raise ValueError(f"评分卡开发验证证据与当前固定记录不一致：{key}")
        return current

    def _assert_calibration_evidence(self, record: ModelChangeRecord) -> dict | None:
        evidence = deepcopy(record.calibration_evidence_json or {})
        if not evidence:
            if record.calibration_snapshot_id or record.calibration_evidence_binding_hash:
                raise ValueError("模型变更单校准证据字段不完整")
            return None
        if not record.calibration_snapshot_id or not record.calibration_evidence_binding_hash:
            raise ValueError("模型变更单校准证据字段不完整")
        if content_hash(evidence) != record.calibration_evidence_binding_hash:
            raise ValueError("模型变更单校准证据绑定哈希不一致")
        analysis = deepcopy(evidence.get("analysis") or {})
        analysis_hash = analysis.pop("evidence_hash", None)
        analysis.pop("generated_at", None)
        if not analysis_hash or content_hash(analysis) != analysis_hash:
            raise ValueError("模型变更单校准分析证据哈希不一致")
        snapshot = self.session.get(RuleCenterReplayDatasetSnapshot, record.calibration_snapshot_id)
        if snapshot is None:
            raise ValueError("模型变更单引用的校准快照不存在")
        if RuleCenterReplayDatasetRepository.snapshot_content_hash(snapshot) != snapshot.content_hash:
            raise ValueError("模型变更单引用的校准快照内容哈希校验失败")
        expected = {
            "dataset_snapshot_id": record.calibration_snapshot_id,
            "dataset_snapshot_hash": snapshot.content_hash,
            "template_key": record.template_key,
            "base_model_version": record.base_version,
            "candidate_config_hash": content_hash(record.config_json),
        }
        for key, expected_value in expected.items():
            if evidence.get(key) != expected_value:
                raise ValueError(f"模型变更单校准证据与当前候选不一致：{key}")
        if evidence.get("analysis", {}).get("model", {}).get("baseline_config_hash") != evidence.get("baseline_config_hash"):
            raise ValueError("模型变更单校准基线配置哈希不一致")
        if evidence.get("schema_version") == "credit-calibration-evidence-v2":
            plan = self.session.get(CreditCalibrationPlan, evidence.get("plan_id"))
            run = self.session.get(CreditCalibrationRun, evidence.get("calibration_run_id"))
            if plan is None or run is None or run.plan_id != plan.id:
                raise ValueError("模型变更单引用的校准方案或运行不存在")
            plan_expected = {
                "plan_code": plan.code, "plan_version": plan.version, "plan_config_hash": plan.config_hash,
                "plan_reviewed_by": plan.reviewed_by, "dataset_snapshot_id": run.dataset_snapshot_id,
                "dataset_snapshot_hash": run.dataset_snapshot_hash,
            }
            for key, expected_value in plan_expected.items():
                if evidence.get(key) != expected_value:
                    raise ValueError(f"模型变更单校准方案证据不一致：{key}")
            if plan.status != "approved" or not plan.reviewed_by or plan.reviewed_by == plan.created_by:
                raise ValueError("模型变更单引用的校准方案未通过有效独立复核")
            if run.plan_config_hash != plan.config_hash or run.evidence_hash != analysis_hash:
                raise ValueError("模型变更单引用的校准运行已失效")
        return evidence

    def list_releases(self, template_key: str | None = None) -> list[dict]:
        statement = select(ModelReleaseRecord).order_by(ModelReleaseRecord.published_at.desc(), ModelReleaseRecord.id.desc())
        if template_key:
            statement = statement.where(ModelReleaseRecord.template_key == template_key)
        return [_model_release_to_dict(record) for record in self.session.scalars(statement).all()]

    def rollback(self, release_id: str, actor_name: str, comment: str) -> dict:
        target = self.session.get(ModelReleaseRecord, release_id)
        if not target:
            raise LookupError("模型发布版本不存在")
        if target.is_active:
            raise ValueError("目标版本已经是当前生效版本")
        self._assert_model_configuration(target.config_json, {"config_hash": target.config_hash})
        current = self.session.scalars(select(ModelReleaseRecord).where(ModelReleaseRecord.template_key == target.template_key, ModelReleaseRecord.is_active.is_(True))).first()
        if current:
            current.is_active = False
            try:
                self.session.flush()
            except (IntegrityError, StaleDataError) as exc:
                self.session.rollback()
                raise ConcurrentUpdateError("模型回滚发生并发冲突，请刷新后重试") from exc
        try:
            target.is_active = True
            self.audit.append("model_release", target.id, "model_release_rolled_back", actor_name, {"template_key": target.template_key, "model_version": target.model_version, "previous_release_id": current.id if current else None, "comment": comment})
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("模型回滚发生并发冲突，请刷新后重试") from exc
        self.session.refresh(target)
        return _model_release_to_dict(target)

    def _commit_change(self, record: ModelChangeRecord, event_type: str, actor_name: str, payload: dict) -> dict:
        try:
            self.session.flush()
            self.audit.append("model_change", record.id, event_type, actor_name, payload)
            result = self._change_to_dict(record)
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("模型变更单发生并发冲突，请刷新后重试") from exc
        return result


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def append(self, aggregate_type: str, aggregate_id: str, event_type: str, actor: str, payload: dict) -> dict:
        tenant_id, scope_type = self._resolve_scope(aggregate_type, aggregate_id, payload)
        existing = self.session.scalars(
            select(AuditEventRecord)
            .where(
                AuditEventRecord.tenant_id == tenant_id,
                AuditEventRecord.aggregate_type == aggregate_type,
                AuditEventRecord.aggregate_id == aggregate_id,
            )
        ).all()
        ordered = _order_hash_chain([_audit_to_dict(row) for row in existing])
        previous_hash = ordered[-1]["event_hash"] if ordered else ""
        event_id = str(uuid4())
        event_hash = audit_event_hash(
            event_id=event_id,
            tenant_id=tenant_id,
            scope_type=scope_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            actor=actor,
            payload=payload,
            previous_hash=previous_hash,
        )
        record = AuditEventRecord(
            id=event_id,
            tenant_id=tenant_id,
            scope_type=scope_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            actor=actor,
            payload=deepcopy(payload),
            previous_hash=previous_hash,
            event_hash=event_hash,
        )
        self.session.add(record)
        self.session.flush()
        return _audit_to_dict(record)

    def append_root_once(self, aggregate_type: str, aggregate_id: str, event_type: str, actor: str, payload: dict) -> tuple[dict, bool]:
        tenant_id, scope_type = self._resolve_scope(aggregate_type, aggregate_id, payload)
        existing = self.session.scalars(
            select(AuditEventRecord).where(
                AuditEventRecord.tenant_id == tenant_id,
                AuditEventRecord.aggregate_type == aggregate_type,
                AuditEventRecord.aggregate_id == aggregate_id,
                AuditEventRecord.event_type == event_type,
            )
        ).first()
        if existing:
            return _audit_to_dict(existing), False
        event_id = str(uuid4())
        event_hash = audit_event_hash(
            event_id=event_id,
            tenant_id=tenant_id,
            scope_type=scope_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            actor=actor,
            payload=payload,
            previous_hash="",
        )
        record = AuditEventRecord(
            id=event_id,
            tenant_id=tenant_id,
            scope_type=scope_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            actor=actor,
            payload=deepcopy(payload),
            previous_hash="",
            event_hash=event_hash,
        )
        try:
            with self.session.begin_nested():
                self.session.add(record)
                self.session.flush()
        except IntegrityError:
            existing = self.session.scalars(
                select(AuditEventRecord).where(
                    AuditEventRecord.tenant_id == tenant_id,
                    AuditEventRecord.aggregate_type == aggregate_type,
                    AuditEventRecord.aggregate_id == aggregate_id,
                    AuditEventRecord.event_type == event_type,
                )
            ).first()
            if not existing:
                raise
            return _audit_to_dict(existing), False
        return _audit_to_dict(record), True

    def list(self, tenant_id: str, aggregate_id: str | None = None) -> list[dict]:
        statement = (
            select(AuditEventRecord)
            .where(AuditEventRecord.tenant_id == tenant_id)
            .order_by(AuditEventRecord.created_at, AuditEventRecord.id)
        )
        if aggregate_id:
            statement = statement.where(AuditEventRecord.aggregate_id == aggregate_id)
        rows = [_audit_to_dict(row) for row in self.session.scalars(statement).all()]
        return _order_hash_chain(rows) if aggregate_id else rows

    def _resolve_scope(self, aggregate_type: str, aggregate_id: str, payload: dict) -> tuple[str, str]:
        if aggregate_type in TENANT_AUDIT_AGGREGATE_MODELS:
            model, identity_field = TENANT_AUDIT_AGGREGATE_MODELS[aggregate_type]
            payload_tenant = payload.get("tenant_id") if isinstance(payload, dict) else None
            stored = self.session.scalar(
                select(model.tenant_id).where(getattr(model, identity_field) == aggregate_id)
            )
            candidates = {
                value.strip()
                for value in (payload_tenant, stored)
                if isinstance(value, str) and value.strip()
            }
            if len(candidates) != 1:
                raise AuditTenantResolutionError(
                    f"审计事件 {aggregate_type}:{aggregate_id} 缺少或存在冲突租户归属"
                )
            tenant_id = candidates.pop()
            return tenant_id, "platform" if tenant_id == PLATFORM_INTERNAL_TENANT_ID else "tenant"
        if aggregate_type in PAYLOAD_TENANT_AUDIT_AGGREGATE_TYPES:
            tenant_id = payload.get("tenant_id") if isinstance(payload, dict) else None
            if not isinstance(tenant_id, str) or not tenant_id.strip():
                raise AuditTenantResolutionError(
                    f"审计事件 {aggregate_type}:{aggregate_id} 缺少明确租户归属"
                )
            tenant_id = tenant_id.strip()
            return tenant_id, "platform" if tenant_id == PLATFORM_INTERNAL_TENANT_ID else "tenant"
        if aggregate_type in PLATFORM_AUDIT_AGGREGATE_TYPES or aggregate_type.startswith(PLATFORM_AUDIT_AGGREGATE_PREFIXES):
            return PLATFORM_INTERNAL_TENANT_ID, "platform"

        payload_tenant = payload.get("tenant_id") if isinstance(payload, dict) else None
        candidates = {
            payload_tenant.strip()
            for payload_tenant in [payload_tenant]
            if isinstance(payload_tenant, str) and payload_tenant.strip()
        }

        if aggregate_type in COMPOSITE_TENANT_AUDIT_AGGREGATE_TYPES:
            tenant_prefix, separator, _ = aggregate_id.partition(":")
            if separator and tenant_prefix:
                candidates.add(tenant_prefix)
        elif aggregate_type == "decision_webhook":
            stored = self.session.scalar(
                select(DecisionJobRecord.tenant_id)
                .join(DecisionWebhookDeliveryRecord, DecisionWebhookDeliveryRecord.job_id == DecisionJobRecord.id)
                .where(DecisionWebhookDeliveryRecord.id == aggregate_id)
            )
            if stored:
                candidates.add(stored)
        elif aggregate_type not in DYNAMIC_TENANT_AUDIT_AGGREGATE_TYPES:
            raise AuditTenantResolutionError(
                f"审计聚合类型 {aggregate_type!r} 尚未声明租户归属策略"
            )

        if not candidates:
            if aggregate_type in DYNAMIC_TENANT_AUDIT_AGGREGATE_TYPES:
                if aggregate_type == "sla_scan" and payload.get("trigger_type") == "manual":
                    raise AuditTenantResolutionError(
                        f"人工 SLA 审计事件 {aggregate_id} 缺少明确租户归属"
                    )
                return PLATFORM_INTERNAL_TENANT_ID, "platform"
            raise AuditTenantResolutionError(
                f"无法确定审计事件 {aggregate_type}:{aggregate_id} 的租户归属"
            )
        if len(candidates) != 1:
            raise AuditTenantResolutionError(
                f"审计事件 {aggregate_type}:{aggregate_id} 存在冲突租户归属: {sorted(candidates)}"
            )
        tenant_id = candidates.pop()
        return (
            (tenant_id, "platform")
            if tenant_id == PLATFORM_INTERNAL_TENANT_ID
            else (tenant_id, "tenant")
        )


class ApprovalCaseRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def save(self, tenant_id: str, case: dict, actor: str = "system", event_type: str = "approval_case_updated", expected_row_version: int | None = None, audit_payload: dict | None = None, commit: bool = True, release_assignment: bool = False) -> dict:
        record = self.session.scalars(
            select(ApprovalCaseRecord).where(
                ApprovalCaseRecord.tenant_id == tenant_id,
                ApprovalCaseRecord.case_id == case["case_id"],
            )
        ).first()
        previous_stage = record.current_stage if record else None
        previous_status = record.status if record else None
        if record is None:
            if case.get("tenant_id") not in {None, tenant_id}:
                raise ValueError("审批申请租户与当前租户不一致")
            record = ApprovalCaseRecord(
                case_id=case["case_id"],
                tenant_id=tenant_id,
                counterparty_id=case["counterparty_id"],
                counterparty_name=case["counterparty_name"],
                application_type=case.get("application_type", "new_credit"),
                source_facility_id=case.get("source_facility_id"),
                decision_execution_id=case.get("decision_execution_id"),
                current_stage=case["current_stage"],
                status=case["status"],
            )
            self.session.add(record)
        else:
            if case.get("tenant_id", tenant_id) != tenant_id or case["counterparty_id"] != record.counterparty_id:
                raise ValueError("审批申请不允许迁移租户或变更客商主体")
            if case.get("decision_execution_id", record.decision_execution_id) != record.decision_execution_id:
                raise ValueError("审批申请不允许变更来源决策执行")
            original_origin = (record.case_data or {}).get("_workflow", {}).get("decision_origin")
            incoming_origin = (case.get("data") or {}).get("_workflow", {}).get("decision_origin")
            if original_origin != incoming_origin:
                raise ValueError("审批申请不允许变更来源决策证据")
            if expected_row_version is not None and record.row_version != expected_row_version:
                raise ConcurrentUpdateError(f"审批记录版本已变化，当前版本为 {record.row_version}")
        try:
            record.current_stage = case["current_stage"]
            record.status = case["status"]
            record.application_type = case.get("application_type", record.application_type or "new_credit")
            record.source_facility_id = case.get("source_facility_id", record.source_facility_id)
            record.completed_stages = deepcopy(case["completed_stages"])
            record.case_data = deepcopy(case["data"])
            record.timeline = deepcopy(case["timeline"])
            if previous_stage != case["current_stage"] or previous_status != case["status"] or release_assignment:
                clear_assignment(record)
            if case["status"] == "待补件":
                record.stage_due_at = None
            elif case["status"] == "处理中" and (
                previous_stage != case["current_stage"]
                or previous_status == "待补件"
                or not record.stage_due_at
            ):
                now = datetime.now(timezone.utc)
                record.stage_started_at = now
                record.stage_due_at = now + timedelta(hours=STAGE_SLA_HOURS.get(case["current_stage"], 24))
            self.session.flush()
            event_payload = {
                "tenant_id": record.tenant_id,
                "counterparty_id": record.counterparty_id,
                "stage": case["current_stage"],
                "status": case["status"],
                "row_version": record.row_version,
            }
            event_payload.update(deepcopy(audit_payload or {}))
            self.audit.append("approval_case", case["case_id"], event_type, actor, event_payload)
            if commit:
                self.session.commit()
        except (StaleDataError, IntegrityError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("审批记录已被其他用户更新，请刷新后重试") from exc
        if commit:
            self.session.refresh(record)
        return _case_to_dict(record)

    def get(self, tenant_id: str, case_id: str) -> dict | None:
        record = self.session.scalars(
            select(ApprovalCaseRecord).where(
                ApprovalCaseRecord.tenant_id == tenant_id,
                ApprovalCaseRecord.case_id == case_id,
            )
        ).first()
        return _case_to_dict(record) if record else None

    def list(self, tenant_id: str, counterparty_id: str | None = None) -> list[dict]:
        statement = (
            select(ApprovalCaseRecord)
            .where(ApprovalCaseRecord.tenant_id == tenant_id)
            .order_by(ApprovalCaseRecord.created_at.desc())
        )
        if counterparty_id:
            statement = statement.where(ApprovalCaseRecord.counterparty_id == counterparty_id)
        rows = self.session.scalars(statement).all()
        return [_case_to_dict(row) for row in rows]

    def latest_renewal(self, tenant_id: str, source_facility_id: str, active_only: bool = False) -> dict | None:
        statement = (
            select(ApprovalCaseRecord)
            .where(
                ApprovalCaseRecord.tenant_id == tenant_id,
                ApprovalCaseRecord.source_facility_id == source_facility_id,
            )
            .order_by(ApprovalCaseRecord.created_at.desc(), ApprovalCaseRecord.case_id.desc())
        )
        if active_only:
            statement = statement.where(ApprovalCaseRecord.status.in_(["处理中", "待补件"]))
        record = self.session.scalars(statement).first()
        return _case_to_dict(record) if record else None


class DecisionGovernanceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def record(self, tenant_id: str, case: dict, variance: dict, actor: str) -> dict:
        if case.get("tenant_id") != tenant_id:
            raise ValueError("审批申请与当前租户不一致")
        existing = self.session.scalars(select(DecisionVarianceRecord).where(
            DecisionVarianceRecord.tenant_id == tenant_id,
            DecisionVarianceRecord.case_id == case["case_id"],
        )).first()
        if existing:
            return _decision_variance_to_dict(existing)
        scoring = case.get("data", {}).get("scoring", {})
        record = DecisionVarianceRecord(
            id=str(uuid4()),
            tenant_id=tenant_id,
            case_id=case["case_id"],
            counterparty_id=case["counterparty_id"],
            counterparty_name=case["counterparty_name"],
            rating_run_id=scoring.get("rating_run_id"),
            model_snapshot_id=scoring.get("model_snapshot_id"),
            direction=variance["direction"],
            materiality=variance["materiality"],
            recommendation_json=deepcopy(variance["recommendation"]),
            decision_json=deepcopy(variance["final_decision"]),
            variance_json={
                "changed_fields": deepcopy(variance["changed_fields"]),
                "deltas": deepcopy(variance["deltas"]),
                "requires_reason": variance["requires_reason"],
                "requires_compensating_controls": variance["requires_compensating_controls"],
            },
            reason_category=variance.get("reason_category"),
            reason_detail=variance.get("reason_detail"),
            compensating_controls=deepcopy(variance.get("compensating_controls", [])),
            decided_by=actor,
        )
        self.session.add(record)
        self.session.flush()
        self.audit.append(
            "approval_case",
            case["case_id"],
            "decision_variance_recorded",
            actor,
            {
                "tenant_id": tenant_id,
                "variance_id": record.id,
                "direction": record.direction,
                "materiality": record.materiality,
                "changed_fields": variance["changed_fields"],
                "reason_category": record.reason_category,
            },
        )
        return _decision_variance_to_dict(record)

    def list(self, tenant_id: str, case_id: str | None = None, direction: str | None = None, materiality: str | None = None) -> list[dict]:
        statement = select(DecisionVarianceRecord).where(
            DecisionVarianceRecord.tenant_id == tenant_id,
        ).order_by(DecisionVarianceRecord.decided_at.desc(), DecisionVarianceRecord.id.desc())
        if case_id:
            statement = statement.where(DecisionVarianceRecord.case_id == case_id)
        if direction:
            statement = statement.where(DecisionVarianceRecord.direction == direction)
        if materiality:
            statement = statement.where(DecisionVarianceRecord.materiality == materiality)
        return [_decision_variance_to_dict(record) for record in self.session.scalars(statement).all()]

    def summary(self, tenant_id: str) -> dict:
        rows = self.list(tenant_id)
        adjusted = [item for item in rows if item["direction"] != "aligned"]
        limit_reductions = [abs(float(item["deltas"]["limit_ratio"])) for item in rows if float(item["deltas"]["limit_amount"]) < 0]
        directions = {key: sum(item["direction"] == key for item in rows) for key in ["aligned", "stricter", "relaxed", "mixed", "rejected"]}
        return {
            "total": len(rows),
            "aligned_count": directions["aligned"],
            "adjusted_count": len(adjusted),
            "material_count": sum(item["materiality"] == "material" for item in rows),
            "relaxation_count": directions["relaxed"] + directions["mixed"],
            "average_limit_reduction_rate": round(sum(limit_reductions) / len(limit_reductions), 4) if limit_reductions else 0,
            "direction_distribution": directions,
            "recent": rows[:8],
        }


class RatingRunRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def save_run(
        self,
        tenant_id: str,
        counterparty: dict,
        template_key: str,
        config: dict,
        result: dict,
        actor: str = "rating-agent",
        case_id: str | None = None,
        commit: bool = True,
        asset_snapshot: dict | None = None,
    ) -> dict:
        config = _materialize_model_runtime_defaults(config)
        config_hash = content_hash(config)
        snapshot = self.session.scalars(
            select(ModelSnapshotRecord).where(
                ModelSnapshotRecord.template_key == template_key,
                ModelSnapshotRecord.model_version == config["version"],
                ModelSnapshotRecord.config_hash == config_hash,
            )
        ).first()
        if snapshot is None:
            snapshot = ModelSnapshotRecord(id=str(uuid4()), template_key=template_key, model_name=config["name"], model_version=config["version"], config_json=deepcopy(config), config_hash=config_hash)
            self.session.add(snapshot)
            self.session.flush()
        frozen_assets = deepcopy(asset_snapshot) if asset_snapshot else {
            "schema_version": "tenant-runtime-assets-v1",
            "capture_status": "legacy_direct_repository_call",
            "model": {
                "asset_type": "model", "key": template_key, "version": config["version"],
                "asset_id": snapshot.id, "config_hash": config_hash,
                "source_scope": "legacy_model_snapshot",
            },
            "scorecard": None, "pipeline": None, "rule_sets": [], "rules": [],
            "degraded_reason": "runtime_resolver_not_supplied",
        }
        frozen_assets.setdefault("schema_version", "tenant-runtime-assets-v1")
        assets_hash = content_hash(frozen_assets)
        run = RatingRunRecord(
            id=str(uuid4()),
            tenant_id=tenant_id,
            counterparty_id=counterparty["id"],
            case_id=case_id,
            template_key=template_key,
            model_snapshot_id=snapshot.id,
            input_json=deepcopy(counterparty),
            input_hash=content_hash(counterparty),
            result_json=deepcopy(result),
            result_hash=content_hash(result),
            asset_snapshot_json=frozen_assets,
            assets_hash=assets_hash,
        )
        self.session.add(run)
        self.audit.append("rating_run", run.id, "rating_completed", actor, {
            "tenant_id": tenant_id, "counterparty_id": counterparty["id"], "case_id": case_id, "model_snapshot_id": snapshot.id,
            "input_hash": run.input_hash, "result_hash": run.result_hash, "assets_hash": assets_hash,
            "asset_resolution_hash": frozen_assets.get("resolution_hash"),
            "data_snapshot_hash": counterparty.get("_data_governance", {}).get("data_snapshot_hash"),
            "mapping_snapshot_hash": counterparty.get("_data_governance", {}).get("mapping_snapshot_hash"),
        })
        self.session.flush()
        if commit:
            self.session.commit()
            self.session.refresh(run)
        return _rating_run_to_dict(run)

    def get(self, tenant_id: str, run_id: str) -> dict | None:
        record = self.session.scalars(select(RatingRunRecord).where(
            RatingRunRecord.tenant_id == tenant_id,
            RatingRunRecord.id == run_id,
        )).first()
        return _rating_run_to_dict(record) if record else None

    def list(self, tenant_id: str, counterparty_id: str | None = None) -> list[dict]:
        statement = select(RatingRunRecord).where(
            RatingRunRecord.tenant_id == tenant_id,
        ).order_by(RatingRunRecord.created_at.desc())
        if counterparty_id:
            statement = statement.where(RatingRunRecord.counterparty_id == counterparty_id)
        return [_rating_run_to_dict(row) for row in self.session.scalars(statement).all()]


class PortfolioRatingBatchRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def list(self, tenant_id: str, template_key: str | None = None, limit: int = 20) -> list[dict]:
        statement = select(PortfolioRatingBatchRecord).where(
            PortfolioRatingBatchRecord.tenant_id == tenant_id,
        ).order_by(PortfolioRatingBatchRecord.created_at.desc())
        if template_key:
            statement = statement.where(PortfolioRatingBatchRecord.template_key == template_key)
        return [_portfolio_rating_batch_to_dict(item) for item in self.session.scalars(statement.limit(limit)).all()]

    def get(self, tenant_id: str, batch_id: str) -> dict | None:
        record = self.session.scalars(select(PortfolioRatingBatchRecord).where(
            PortfolioRatingBatchRecord.tenant_id == tenant_id,
            PortfolioRatingBatchRecord.id == batch_id,
        )).first()
        return _portfolio_rating_batch_to_dict(record) if record else None

    def get_by_key(self, tenant_id: str, batch_key: str) -> dict | None:
        record = self.session.scalars(
            select(PortfolioRatingBatchRecord).where(
                PortfolioRatingBatchRecord.tenant_id == tenant_id,
                PortfolioRatingBatchRecord.batch_key == batch_key,
            )
        ).first()
        return _portfolio_rating_batch_to_dict(record) if record else None

    def create(self, tenant_id: str, payload: dict, actor: str, actor_name: str) -> dict:
        existing = self.get_by_key(tenant_id, payload["batch_key"])
        if existing:
            if existing["request_hash"] != payload["request_hash"]:
                raise ValueError("批次编号已存在，但模型、范围或输入快照已变化")
            return {**existing, "idempotent": True}
        record = PortfolioRatingBatchRecord(
            id=str(uuid4()),
            tenant_id=tenant_id,
            batch_key=payload["batch_key"],
            request_hash=payload["request_hash"],
            template_key=payload["template_key"],
            model_version=payload["model_version"],
            model_snapshot_id=payload.get("model_snapshot_id"),
            scope_type=payload["scope_type"],
            status=payload["status"],
            candidate_count=payload["candidate_count"],
            success_count=payload["success_count"],
            skipped_count=payload["skipped_count"],
            summary_json=deepcopy(payload["summary"]),
            results_json=deepcopy(payload["results"]),
            skipped_json=deepcopy(payload["skipped"]),
            result_hash=payload["result_hash"],
            asset_snapshot_json=deepcopy(payload["asset_snapshot"]),
            assets_hash=payload["assets_hash"],
            created_by=actor,
            created_by_name=actor_name,
        )
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("portfolio_rating_batch", record.id, "portfolio_rating_completed", actor, {
                "tenant_id": tenant_id,
                "batch_key": record.batch_key,
                "template_key": record.template_key,
                "model_version": record.model_version,
                "scope_type": record.scope_type,
                "candidate_count": record.candidate_count,
                "success_count": record.success_count,
                "skipped_count": record.skipped_count,
                "request_hash": record.request_hash,
                "result_hash": record.result_hash,
                "assets_hash": record.assets_hash,
                "asset_resolution_hash": record.asset_snapshot_json.get("resolution_hash"),
            })
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("组合评级批次发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return {**_portfolio_rating_batch_to_dict(record), "idempotent": False}

    def rollback(self) -> None:
        self.session.rollback()


class CreditReportRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def list(self, tenant_id: str, case_id: str | None = None, counterparty_id: str | None = None) -> list[dict]:
        statement = select(CreditReportRecord).where(
            CreditReportRecord.tenant_id == tenant_id,
        ).order_by(CreditReportRecord.created_at.desc(), CreditReportRecord.report_version.desc())
        if case_id:
            statement = statement.where(CreditReportRecord.case_id == case_id)
        if counterparty_id:
            statement = statement.where(CreditReportRecord.counterparty_id == counterparty_id)
        return [_credit_report_to_dict(record) for record in self.session.scalars(statement).all()]

    def get(self, tenant_id: str, report_id: str) -> dict | None:
        record = self.session.scalars(select(CreditReportRecord).where(
            CreditReportRecord.tenant_id == tenant_id,
            CreditReportRecord.id == report_id,
        )).first()
        return _credit_report_to_dict(record) if record else None

    def get_by_case_snapshot(self, tenant_id: str, case_id: str, snapshot_hash: str) -> dict | None:
        record = self.session.scalars(
            select(CreditReportRecord).where(
                CreditReportRecord.tenant_id == tenant_id,
                CreditReportRecord.case_id == case_id,
                CreditReportRecord.snapshot_hash == snapshot_hash,
            )
        ).first()
        return _credit_report_to_dict(record) if record else None

    def next_version(self, tenant_id: str, case_id: str) -> int:
        rows = self.session.scalars(select(CreditReportRecord.report_version).where(
            CreditReportRecord.tenant_id == tenant_id,
            CreditReportRecord.case_id == case_id,
        )).all()
        return max(rows, default=0) + 1

    def create(self, tenant_id: str, metadata: dict, actor: str) -> tuple[dict, bool]:
        record = CreditReportRecord(tenant_id=tenant_id, **metadata, created_by=actor)
        self.session.add(record)
        try:
            self.session.flush()
            event_payload = {
                "tenant_id": tenant_id,
                "report_no": record.report_no,
                "case_id": record.case_id,
                "counterparty_id": record.counterparty_id,
                "report_version": record.report_version,
                "snapshot_hash": record.snapshot_hash,
                "pdf_sha256": record.pdf_sha256,
                "object_version_id": record.object_version_id,
                "size_bytes": record.size_bytes,
            }
            self.audit.append("credit_report", record.id, "credit_report_sealed", actor, event_payload)
            self.audit.append("approval_case", record.case_id, "credit_report_generated", actor, event_payload)
            result = _credit_report_to_dict(record)
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            existing = self.session.scalars(
                select(CreditReportRecord).where(
                    CreditReportRecord.tenant_id == tenant_id,
                    CreditReportRecord.case_id == metadata["case_id"],
                    CreditReportRecord.snapshot_hash == metadata["snapshot_hash"],
                )
            ).first()
            if existing:
                return _credit_report_to_dict(existing), True
            raise ConcurrentUpdateError("信用报告归档发生并发冲突，请刷新后重试") from exc
        # The server defaults are already loaded by flush. A postcommit refresh
        # failure must not escape as an upload failure and delete the sealed PDF.
        return result, False


class DocumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def create(self, tenant_id: str, metadata: dict, actor: str, correction_id: str | None = None, assignment_subject: str | None = None) -> dict:
        metadata.setdefault("created_at", datetime.now(timezone.utc))
        record = DocumentRecord(tenant_id=tenant_id, **metadata)
        correction = None
        if correction_id:
            correction = self.session.scalars(select(DocumentCorrectionRecord).where(
                DocumentCorrectionRecord.tenant_id == tenant_id,
                DocumentCorrectionRecord.id == correction_id,
            )).first()
            if not correction:
                raise LookupError("补件任务不存在")
            if correction.status != "open":
                raise ValueError("补件任务当前不允许上传替换资料")
            if assignment_is_active(correction) and correction.assigned_to != assignment_subject:
                raise TaskOwnershipConflict(f"补件任务已由{correction.assigned_to_name or '其他人员'}认领")
            if correction.counterparty_id != record.counterparty_id or correction.case_id != record.case_id or correction.document_type != record.document_type:
                raise ValueError("替换资料与补件任务的企业、审批单或资料类型不匹配")
        self.session.add(record)
        self.audit.append(
            "document",
            record.id,
            "document_uploaded",
            actor,
            {"tenant_id": tenant_id, "counterparty_id": record.counterparty_id, "case_id": record.case_id, "document_type": record.document_type, "sha256": record.sha256, "size_bytes": record.size_bytes, "object_version_id": record.object_version_id},
        )
        if correction:
            self.session.flush()
            version_ids = list(correction.version_document_ids_json or [])
            if record.id not in version_ids:
                version_ids.append(record.id)
            correction.current_document_id = record.id
            correction.version_document_ids_json = version_ids
            correction.status = "resubmitted"
            correction.assigned_role, correction.sla_started_at, correction.sla_due_at = correction_sla_window("resubmitted", datetime.now(timezone.utc))
            clear_assignment(correction)
            correction.attempt_count += 1
            correction.resolved_by = None
            correction.resolved_by_name = None
            correction.resolved_at = None
            self.audit.append(
                "document_correction",
                correction.id,
                "correction_resubmitted",
                actor,
                {
                    "replacement_document_id": record.id,
                    "attempt_count": correction.attempt_count,
                    "version_document_ids": version_ids,
                    "assigned_role": correction.assigned_role,
                    "sla_due_at": correction.sla_due_at.isoformat(),
                },
            )
            self._notify_correction_lifecycle(
                correction,
                event="resubmitted",
                roles={correction.assigned_role},
                level="resubmitted",
                title="补件新版本待复核",
                message=f"{correction.document_type} 已提交第 {correction.attempt_count} 个替换版本，请完成独立复核。",
            )
        try:
            self.session.commit()
        except StaleDataError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("补件任务已被其他用户更新，请刷新后重试") from exc
        self.session.refresh(record)
        return _document_to_dict(record)

    def get(self, tenant_id: str, document_id: str) -> dict | None:
        record = self.session.scalars(select(DocumentRecord).where(
            DocumentRecord.tenant_id == tenant_id,
            DocumentRecord.id == document_id,
        )).first()
        return _document_to_dict(record) if record else None

    def record_download_prepared(self, tenant_id: str, document: dict, subject: str, client_id: str) -> dict:
        # Lock only after storage I/O. PostgreSQL serializes concurrent download
        # appends; the existing unique-parent constraint still prevents forks.
        record = self.session.scalar(select(DocumentRecord).where(
            DocumentRecord.tenant_id == tenant_id,
            DocumentRecord.id == document["id"],
        ).with_for_update().execution_options(populate_existing=True))
        if record is None or _document_to_dict(record) != document:
            raise ConcurrentUpdateError("资料已更新，请刷新后重新下载")
        event = self.audit.append("document", record.id, "document_download_prepared", subject, {
            "tenant_id": tenant_id, "client_id": client_id, "subject": subject,
            "document_id": record.id, "counterparty_id": record.counterparty_id,
            "case_id": record.case_id, "document_row_version": record.row_version,
            "sha256": record.sha256, "size_bytes": record.size_bytes, "object_version_id": record.object_version_id,
        })
        # Commit before returning bytes; this does not modify the document or
        # claim that a browser actually received the complete response.
        self.session.commit()
        return event

    def list(self, tenant_id: str, counterparty_id: str | None = None, case_id: str | None = None) -> list[dict]:
        statement = select(DocumentRecord).where(
            DocumentRecord.tenant_id == tenant_id,
        ).order_by(DocumentRecord.created_at.desc())
        if counterparty_id:
            statement = statement.where(DocumentRecord.counterparty_id == counterparty_id)
        if case_id:
            statement = statement.where(DocumentRecord.case_id == case_id)
        return [_document_to_dict(row) for row in self.session.scalars(statement).all()]

    def carry_over(self, tenant_id: str, metadata_rows: list[dict], actor_name: str) -> dict:
        if not metadata_rows:
            return {"documents": [], "created_ids": [], "idempotent": True}
        case_id = metadata_rows[0]["case_id"]
        source_ids = [row["source_document_id"] for row in metadata_rows]
        existing_rows = self.session.scalars(
            select(DocumentRecord).where(
                DocumentRecord.tenant_id == tenant_id,
                DocumentRecord.case_id == case_id,
                DocumentRecord.source_document_id.in_(source_ids),
            )
        ).all()
        existing_by_source = {row.source_document_id: row for row in existing_rows}
        created_ids: list[str] = []
        result_records = list(existing_rows)
        try:
            for input_row in metadata_rows:
                source_id = input_row["source_document_id"]
                if source_id in existing_by_source:
                    continue
                metadata = deepcopy(input_row)
                source_row_version = metadata.pop("source_row_version")
                source = self.session.scalars(select(DocumentRecord).where(
                    DocumentRecord.tenant_id == tenant_id,
                    DocumentRecord.id == source_id,
                )).first()
                if not source:
                    raise LookupError("待承接的来源资料不存在")
                if source.row_version != source_row_version or source.review_status != "verified":
                    raise ConcurrentUpdateError(f"{source.document_type} 的核验状态已变化，请刷新后重试")
                if source.counterparty_id != metadata["counterparty_id"]:
                    raise ValueError("来源资料与续授信企业不一致")
                record = DocumentRecord(tenant_id=tenant_id, **metadata)
                self.session.add(record)
                self.session.flush()
                created_ids.append(record.id)
                result_records.append(record)
                self.audit.append(
                    "document",
                    record.id,
                    "renewal_document_carried_over",
                    actor_name,
                    {
                        "object_version_id": record.object_version_id,
                        "source_object_version_id": source.object_version_id,
                        "case_id": record.case_id,
                        "tenant_id": tenant_id,
                        "source_document_id": source.id,
                        "source_case_id": source.case_id,
                        "document_type": record.document_type,
                        "sha256": record.sha256,
                    },
                )
                self.audit.append(
                    "document",
                    source.id,
                    "document_reused_for_renewal",
                    actor_name,
                    {"tenant_id": tenant_id, "target_document_id": record.id, "target_case_id": record.case_id},
                )
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raced = self.session.scalars(
                select(DocumentRecord).where(
                    DocumentRecord.tenant_id == tenant_id,
                    DocumentRecord.case_id == case_id,
                    DocumentRecord.source_document_id.in_(source_ids),
                )
            ).all()
            if len(raced) == len(set(source_ids)):
                return {"documents": [_document_to_dict(row) for row in raced], "created_ids": [], "idempotent": True}
            raise ConcurrentUpdateError("续授信资料承接发生并发冲突，请刷新后重试") from exc
        return {
            "documents": [_document_to_dict(row) for row in result_records],
            "created_ids": created_ids,
            "idempotent": not created_ids,
        }

    def get_correction(self, tenant_id: str, correction_id: str) -> dict | None:
        record = self.session.scalars(select(DocumentCorrectionRecord).where(
            DocumentCorrectionRecord.tenant_id == tenant_id,
            DocumentCorrectionRecord.id == correction_id,
        )).first()
        return _document_correction_to_dict(record) if record else None

    def list_corrections(self, tenant_id: str, counterparty_id: str | None = None, case_id: str | None = None) -> list[dict]:
        statement = select(DocumentCorrectionRecord).where(
            DocumentCorrectionRecord.tenant_id == tenant_id,
        ).order_by(DocumentCorrectionRecord.created_at.desc())
        if counterparty_id:
            statement = statement.where(DocumentCorrectionRecord.counterparty_id == counterparty_id)
        if case_id:
            statement = statement.where(DocumentCorrectionRecord.case_id == case_id)
        return [_document_correction_to_dict(row) for row in self.session.scalars(statement).all()]

    def list_correction_workbench(self, tenant_id: str, active_only: bool = True) -> list[dict]:
        statement = select(DocumentCorrectionRecord).where(
            DocumentCorrectionRecord.tenant_id == tenant_id,
        ).order_by(
            DocumentCorrectionRecord.sla_due_at.asc(),
            DocumentCorrectionRecord.created_at.desc(),
        )
        if active_only:
            statement = statement.where(DocumentCorrectionRecord.status.in_(["open", "resubmitted"]))
        records = self.session.scalars(statement).all()
        if not records:
            return []
        case_ids = {record.case_id for record in records if record.case_id}
        case_names = {
            row.case_id: row.counterparty_name
            for row in self.session.scalars(select(ApprovalCaseRecord).where(
                ApprovalCaseRecord.tenant_id == tenant_id,
                ApprovalCaseRecord.case_id.in_(case_ids),
            )).all()
        } if case_ids else {}
        record_ids = [record.id for record in records]
        action_events = self.session.scalars(
            select(AuditEventRecord)
            .where(
                AuditEventRecord.tenant_id == tenant_id,
                AuditEventRecord.aggregate_type == "document_correction",
                AuditEventRecord.aggregate_id.in_(record_ids),
            )
            .order_by(AuditEventRecord.created_at, AuditEventRecord.id)
        ).all()
        raw_events_by_id: dict[str, list[dict]] = {}
        for event in action_events:
            raw_events_by_id.setdefault(event.aggregate_id, []).append(_audit_to_dict(event))
        action_event_types = {"correction_manually_reminded", "correction_reassigned", "correction_sla_extended"}
        events_by_id = {
            record_id: [
                {
                    "event_type": event["event_type"],
                    "actor": event["actor"],
                    "reason": event["payload"].get("reason", ""),
                    "detail": event["payload"].get("detail", ""),
                    "created_at": event["created_at"],
                }
                for event in reversed(_order_hash_chain(events))
                if event["event_type"] in action_event_types
            ][:5]
            for record_id, events in raw_events_by_id.items()
        }
        result = []
        for record in records:
            item = _document_correction_to_dict(record)
            item["counterparty_name"] = case_names.get(record.case_id, record.counterparty_id)
            item["recent_actions"] = events_by_id.get(record.id, [])
            result.append(item)
        return result

    def _notify_correction_lifecycle(
        self,
        correction: DocumentCorrectionRecord,
        *,
        event: str,
        roles: set[str],
        level: str,
        title: str,
        message: str,
        severity: str = "info",
        action_page: str = "documents",
    ) -> None:
        if not correction.case_id:
            return
        notifications = NotificationRepository(self.session)
        for role in sorted(roles):
            notifications.create_if_absent(
                correction.tenant_id,
                {
                    "case_id": correction.case_id,
                    "counterparty_id": correction.counterparty_id,
                    "recipient_role": role,
                    "category": "document_correction",
                    "level": level,
                    "severity": severity,
                    "title": title,
                    "message": message,
                    "action_json": {
                        "page": action_page,
                        "counterparty_id": correction.counterparty_id,
                        "case_id": correction.case_id,
                        "correction_id": correction.id,
                    },
                    "dedup_key": f"correction-lifecycle:{correction.id}:{event}:{correction.attempt_count}:{role}",
                    "status": "unread",
                }
            )

    def act_on_correction(
        self,
        tenant_id: str,
        correction_id: str,
        expected_row_version: int,
        action: str,
        reason: str,
        actor: str,
        assigned_role: str | None = None,
        extension_hours: int | None = None,
    ) -> dict:
        record = self.session.scalars(select(DocumentCorrectionRecord).where(
            DocumentCorrectionRecord.tenant_id == tenant_id,
            DocumentCorrectionRecord.id == correction_id,
        )).first()
        if not record:
            raise LookupError("补件任务不存在")
        if record.status not in {"open", "resubmitted"}:
            raise ValueError("已结束的补件任务不能继续处置")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("补件任务已被其他人员更新，请刷新后重试")
        now = datetime.now(timezone.utc)
        event_type: str
        event_payload = {"action": action, "reason": reason}
        notification_roles: set[str] = set()
        notification_level: str
        notification_title: str
        notification_message: str

        if action == "remind":
            if not record.case_id:
                raise ValueError("未关联审批申请的补件任务不能发送站内催办")
            if record.last_reminded_at and (now - correction_as_utc(record.last_reminded_at)).total_seconds() < MIN_MANUAL_REMINDER_INTERVAL_SECONDS:
                raise ValueError("同一补件任务两次人工催办至少间隔 30 分钟")
            record.reminder_count += 1
            record.last_reminded_at = now
            notification_roles = {record.assigned_role}
            if record.status == "open":
                notification_roles.add("client")
            notification_level = "reminder"
            notification_title = "补件任务人工催办"
            notification_message = f"{record.document_type} 补件任务待处理，请在 {record.sla_due_at.isoformat()} 前完成。催办原因：{reason}"
            event_type = "correction_manually_reminded"
            event_payload.update(
                {
                    "reminder_count": record.reminder_count,
                    "recipient_roles": sorted(notification_roles),
                    "detail": f"第 {record.reminder_count} 次人工催办",
                }
            )
        elif action == "reassign":
            allowed_roles = {
                "open": {"client", "relationship_manager"},
                "resubmitted": {"risk_manager", "approver"},
            }[record.status]
            if assigned_role not in allowed_roles:
                raise ValueError("目标角色不具备当前补件节点的实际处理权限")
            if assigned_role == record.assigned_role:
                raise ValueError("目标角色与当前责任角色相同")
            previous_role = record.assigned_role
            previous_assignee = record.assigned_to
            previous_assignee_name = record.assigned_to_name
            record.assigned_role = assigned_role
            clear_assignment(record)
            notification_roles = {assigned_role}
            notification_level = "assignment"
            notification_title = "补件任务已转派"
            notification_message = f"{record.document_type} 补件任务已转派给当前角色，截止时间 {record.sla_due_at.isoformat()}。转派原因：{reason}"
            event_type = "correction_reassigned"
            event_payload.update(
                {
                    "previous_role": previous_role,
                    "previous_assignee": previous_assignee,
                    "previous_assignee_name": previous_assignee_name,
                    "assigned_role": assigned_role,
                    "detail": f"{previous_role} → {assigned_role}",
                }
            )
        elif action == "extend":
            if not extension_hours:
                raise ValueError("延期操作必须指定延期小时数")
            if record.extension_count >= MAX_CORRECTION_EXTENSION_COUNT:
                raise ValueError("单个补件任务最多允许延期 3 次")
            if record.total_extension_hours + extension_hours > MAX_TOTAL_CORRECTION_EXTENSION_HOURS:
                raise ValueError("单个补件任务累计延期不能超过 168 小时")
            previous_due_at = record.sla_due_at
            record.sla_due_at = record.sla_due_at + timedelta(hours=extension_hours)
            record.extension_count += 1
            record.total_extension_hours += extension_hours
            notification_roles = {record.assigned_role}
            if record.status == "open":
                notification_roles.add("client")
            notification_level = "extension"
            notification_title = "补件任务 SLA 已延期"
            notification_message = f"{record.document_type} 补件任务延期 {extension_hours} 小时，新截止时间 {record.sla_due_at.isoformat()}。延期原因：{reason}"
            event_type = "correction_sla_extended"
            event_payload.update(
                {
                    "extension_hours": extension_hours,
                    "previous_due_at": previous_due_at.isoformat(),
                    "sla_due_at": record.sla_due_at.isoformat(),
                    "extension_count": record.extension_count,
                    "total_extension_hours": record.total_extension_hours,
                    "detail": f"延期 {extension_hours} 小时",
                }
            )
        else:
            raise ValueError("不支持的补件处置动作")

        try:
            self.session.flush()
            self.audit.append("document_correction", record.id, event_type, actor, event_payload)
            if record.case_id:
                notifications = NotificationRepository(self.session)
                for role in sorted(notification_roles):
                    notifications.create_if_absent(
                        record.tenant_id,
                        {
                            "case_id": record.case_id,
                            "counterparty_id": record.counterparty_id,
                            "recipient_role": role,
                            "category": "document_correction",
                            "level": notification_level,
                            "severity": "warning" if action == "remind" else "info",
                            "title": notification_title,
                            "message": notification_message,
                            "action_json": {
                                "page": "documents",
                                "counterparty_id": record.counterparty_id,
                                "case_id": record.case_id,
                                "correction_id": record.id,
                            },
                            "dedup_key": f"correction-action:{record.id}:{record.row_version}:{action}:{role}",
                            "status": "unread",
                        }
                    )
            self.session.commit()
        except StaleDataError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("补件任务已被其他人员更新，请刷新后重试") from exc
        self.session.refresh(record)
        return _document_correction_to_dict(record)

    def link_case(
        self,
        tenant_id: str,
        document_id: str,
        case_id: str,
        expected_row_version: int,
        actor_name: str,
    ) -> dict:
        record = self.session.scalars(select(DocumentRecord).where(
            DocumentRecord.tenant_id == tenant_id,
            DocumentRecord.id == document_id,
        )).first()
        if not record:
            raise LookupError("资料不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("资料归属已更新，请刷新后重试")
        if record.case_id and record.case_id != case_id:
            raise ValueError("资料已关联其他审批申请，不能直接改绑")
        if record.case_id == case_id:
            return _document_to_dict(record)
        record.case_id = case_id
        try:
            self.session.flush()
            self.audit.append(
                "document",
                record.id,
                "document_linked_to_case",
                actor_name,
                {"tenant_id": tenant_id, "case_id": case_id, "counterparty_id": record.counterparty_id},
            )
            self.session.commit()
        except StaleDataError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("资料归属已被其他用户更新，请刷新后重试") from exc
        self.session.refresh(record)
        return _document_to_dict(record)

    def review(
        self,
        tenant_id: str,
        document_id: str,
        expected_row_version: int,
        decision: str,
        comment: str,
        checks: list[dict],
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        record = self.session.scalars(select(DocumentRecord).where(
            DocumentRecord.tenant_id == tenant_id,
            DocumentRecord.id == document_id,
        )).first()
        if not record:
            raise LookupError("资料不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError("资料检查状态已更新，请刷新后重试")
        if record.source_document_id:
            raise ValueError("历史承接资料沿用原核验结论，不能直接改写；如需更新请上传本次新版本")
        if record.uploaded_by == actor_subject:
            raise PermissionError("资料上传人与检查人必须分离")
        active_correction = self.session.scalars(
            select(DocumentCorrectionRecord).where(
                DocumentCorrectionRecord.tenant_id == tenant_id,
                DocumentCorrectionRecord.current_document_id == document_id,
                DocumentCorrectionRecord.status.in_(["open", "resubmitted"]),
            ).order_by(DocumentCorrectionRecord.created_at.desc())
        ).first()
        if active_correction and assignment_is_active(active_correction) and active_correction.assigned_to != actor_subject:
            raise TaskOwnershipConflict(f"补件任务已由{active_correction.assigned_to_name or '其他人员'}认领")
        if decision == "verify" and any(item.get("status") != "pass" for item in checks):
            raise ValueError("核验通过要求全部检查项均为通过，不能包含不通过或不适用")
        record.checklist_json = deepcopy(checks)
        record.review_status = {
            "verify": "verified",
            "needs_supplement": "needs_supplement",
            "reject": "rejected",
        }[decision]
        record.status = {
            "verify": "已核验",
            "needs_supplement": "待补充",
            "reject": "已驳回",
        }[decision]
        record.review_comment = comment
        record.reviewed_by = actor_subject
        record.reviewed_by_name = actor_name
        record.reviewed_at = datetime.now(timezone.utc)
        try:
            self.session.flush()
            self._update_correction_after_review(record, decision, comment, checks, actor_subject, actor_name)
            self.audit.append(
                "document",
                record.id,
                "document_reviewed",
                actor_name,
                {
                    "tenant_id": tenant_id,
                    "object_version_id": record.object_version_id,
                    "decision": decision,
                    "review_status": record.review_status,
                    "checks": checks,
                    "comment": comment,
                },
            )
            self.session.commit()
        except StaleDataError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("资料检查状态已被其他用户更新，请刷新后重试") from exc
        self.session.refresh(record)
        return _document_to_dict(record)

    def _update_correction_after_review(
        self,
        document: DocumentRecord,
        decision: str,
        comment: str,
        checks: list[dict],
        actor_subject: str,
        actor_name: str,
    ) -> None:
        correction = self.session.scalars(
            select(DocumentCorrectionRecord).where(
                DocumentCorrectionRecord.tenant_id == document.tenant_id,
                DocumentCorrectionRecord.current_document_id == document.id,
                DocumentCorrectionRecord.status.in_(["open", "resubmitted"]),
            ).order_by(DocumentCorrectionRecord.created_at.desc())
        ).first()
        now = datetime.now(timezone.utc)
        failed_check_keys = [item["key"] for item in checks if item.get("status") != "pass"]
        if decision == "needs_supplement":
            assigned_role, sla_started_at, sla_due_at = correction_sla_window("open", now)
            if not correction:
                correction = DocumentCorrectionRecord(
                    id=str(uuid4()),
                    tenant_id=document.tenant_id,
                    counterparty_id=document.counterparty_id,
                    case_id=document.case_id,
                    document_type=document.document_type,
                    original_document_id=document.id,
                    current_document_id=document.id,
                    version_document_ids_json=[document.id],
                    status="open",
                    reason=comment,
                    failed_check_keys_json=failed_check_keys,
                    attempt_count=0,
                    requested_by=actor_subject,
                    requested_by_name=actor_name,
                    requested_at=now,
                    assigned_role=assigned_role,
                    sla_started_at=sla_started_at,
                    sla_due_at=sla_due_at,
                )
                self.session.add(correction)
                event_type = "correction_requested"
            else:
                correction.status = "open"
                correction.reason = comment
                correction.failed_check_keys_json = failed_check_keys
                correction.requested_by = actor_subject
                correction.requested_by_name = actor_name
                correction.requested_at = now
                correction.assigned_role = assigned_role
                clear_assignment(correction)
                correction.sla_started_at = sla_started_at
                correction.sla_due_at = sla_due_at
                correction.resolved_by = None
                correction.resolved_by_name = None
                correction.resolved_at = None
                event_type = "correction_reopened"
            self.session.flush()
            self._pause_approval_case_for_correction(correction, actor_name, event_type)
            self.audit.append(
                "document_correction",
                correction.id,
                event_type,
                actor_name,
                {
                    "document_id": document.id,
                    "reason": comment,
                    "failed_check_keys": failed_check_keys,
                    "attempt_count": correction.attempt_count,
                    "assigned_role": correction.assigned_role,
                    "sla_due_at": correction.sla_due_at.isoformat(),
                },
            )
            self._notify_correction_lifecycle(
                correction,
                event=event_type,
                roles={"client", "relationship_manager"},
                level="task_created" if event_type == "correction_requested" else "reopened",
                title="新增补件任务" if event_type == "correction_requested" else "补件任务已重新打开",
                message=f"{correction.document_type} 需补充，请在 {correction.sla_due_at.isoformat()} 前提交替换资料。原因：{comment}",
                severity="warning",
            )
        elif correction and correction.status == "resubmitted":
            if decision == "verify":
                correction.status = "closed"
                clear_assignment(correction)
                correction.resolved_by = actor_subject
                correction.resolved_by_name = actor_name
                correction.resolved_at = now
                self.session.flush()
                resumed_case = self._resume_approval_case_after_corrections(correction, actor_name)
                event_type = "correction_closed"
            else:
                assigned_role, sla_started_at, sla_due_at = correction_sla_window("open", now)
                correction.status = "open"
                correction.reason = comment
                correction.failed_check_keys_json = failed_check_keys
                correction.requested_by = actor_subject
                correction.requested_by_name = actor_name
                correction.requested_at = now
                correction.assigned_role = assigned_role
                clear_assignment(correction)
                correction.sla_started_at = sla_started_at
                correction.sla_due_at = sla_due_at
                correction.resolved_by = None
                correction.resolved_by_name = None
                correction.resolved_at = None
                self.session.flush()
                self._pause_approval_case_for_correction(correction, actor_name, "correction_resubmission_rejected")
                event_type = "correction_resubmission_rejected"
                resumed_case = None
            self.audit.append(
                "document_correction",
                correction.id,
                event_type,
                actor_name,
                {
                    "document_id": document.id,
                    "decision": decision,
                    "comment": comment,
                    "failed_check_keys": failed_check_keys,
                    "attempt_count": correction.attempt_count,
                    "status": correction.status,
                    "assigned_role": correction.assigned_role,
                    "sla_due_at": correction.sla_due_at.isoformat(),
                },
            )
            if decision == "verify":
                self._notify_correction_lifecycle(
                    correction,
                    event=event_type,
                    roles={"client", "relationship_manager"},
                    level="completed",
                    title="补件资料已核验通过",
                    message=f"{correction.document_type} 的替换版本已核验通过，补件任务已完成。",
                    action_page="approvals",
                )
                if resumed_case:
                    self._notify_correction_lifecycle(
                        correction,
                        event="approval_resumed",
                        roles=set(APPROVAL_STAGE_ROLES.get(resumed_case.current_stage, set())),
                        level="resumed",
                        title="审批流程已恢复",
                        message=f"全部补件任务已完成，{stage_label(resumed_case.current_stage)}环节已恢复并重新计算 SLA。",
                        action_page="approvals",
                    )
            else:
                self._notify_correction_lifecycle(
                    correction,
                    event=event_type,
                    roles={"client", "relationship_manager"},
                    level="reopened",
                    title="补件新版本未通过",
                    message=f"{correction.document_type} 的替换版本未通过复核，请重新提交。原因：{comment}",
                    severity="warning",
                )

    def _pause_approval_case_for_correction(
        self,
        correction: DocumentCorrectionRecord,
        actor_name: str,
        source_event: str,
    ) -> None:
        if not correction.case_id:
            return
        case = self.session.scalars(select(ApprovalCaseRecord).where(
            ApprovalCaseRecord.tenant_id == correction.tenant_id,
            ApprovalCaseRecord.case_id == correction.case_id,
        )).first()
        if not case or case.status in {"已完成", "已拒绝", "已撤回"}:
            return
        case.status = "待补件"
        case.stage_due_at = None
        clear_assignment(case)
        data = deepcopy(case.case_data or {})
        workflow = data.setdefault("_workflow", {})
        correction_ids = self.session.scalars(
            select(DocumentCorrectionRecord.id).where(
                DocumentCorrectionRecord.tenant_id == correction.tenant_id,
                DocumentCorrectionRecord.case_id == correction.case_id,
                DocumentCorrectionRecord.status.in_(["open", "resubmitted"]),
            ).order_by(DocumentCorrectionRecord.created_at, DocumentCorrectionRecord.id)
        ).all()
        workflow["active_document_correction_ids"] = correction_ids
        workflow["document_correction_paused_at"] = datetime.now(timezone.utc).isoformat()
        case.case_data = data
        timeline = list(case.timeline or [])
        timeline.append(
            {
                "类型": "资料退补",
                "环节": stage_label(case.current_stage),
                "处理人": actor_name,
                "处理时间": datetime.now(timezone.utc).isoformat(),
                "处理结果": f"{correction.document_type} 需补充，审批 SLA 已暂停",
            }
        )
        case.timeline = timeline
        self.session.flush()
        self.audit.append(
            "approval_case",
            case.case_id,
            "approval_paused_for_document_correction",
            actor_name,
            {
                "correction_id": correction.id,
                "document_type": correction.document_type,
                "source_event": source_event,
                "active_document_correction_ids": correction_ids,
                "stage": case.current_stage,
            },
        )

    def _resume_approval_case_after_corrections(
        self,
        correction: DocumentCorrectionRecord,
        actor_name: str,
    ) -> ApprovalCaseRecord | None:
        if not correction.case_id:
            return None
        case = self.session.scalars(select(ApprovalCaseRecord).where(
            ApprovalCaseRecord.tenant_id == correction.tenant_id,
            ApprovalCaseRecord.case_id == correction.case_id,
        )).first()
        if not case or case.status != "待补件":
            return None
        remaining = self.session.scalars(
            select(DocumentCorrectionRecord.id).where(
                DocumentCorrectionRecord.tenant_id == correction.tenant_id,
                DocumentCorrectionRecord.case_id == correction.case_id,
                DocumentCorrectionRecord.status.in_(["open", "resubmitted"]),
            ).order_by(DocumentCorrectionRecord.created_at, DocumentCorrectionRecord.id)
        ).all()
        data = deepcopy(case.case_data or {})
        workflow = data.setdefault("_workflow", {})
        workflow["active_document_correction_ids"] = list(remaining)
        case.case_data = data
        if remaining:
            self.session.flush()
            return None
        now = datetime.now(timezone.utc)
        case.status = "处理中"
        case.stage_started_at = now
        case.stage_due_at = now + timedelta(hours=STAGE_SLA_HOURS.get(case.current_stage, 24))
        workflow["document_correction_resumed_at"] = now.isoformat()
        case.case_data = data
        timeline = list(case.timeline or [])
        timeline.append(
            {
                "类型": "补件恢复",
                "环节": stage_label(case.current_stage),
                "处理人": actor_name,
                "处理时间": now.isoformat(),
                "处理结果": "全部补件任务已核验通过，审批流程恢复并重新计算环节 SLA",
            }
        )
        case.timeline = timeline
        self.session.flush()
        self.audit.append(
            "approval_case",
            case.case_id,
            "approval_resumed_after_document_corrections",
            actor_name,
            {
                "correction_id": correction.id,
                "stage": case.current_stage,
                "stage_started_at": case.stage_started_at.isoformat(),
                "stage_due_at": case.stage_due_at.isoformat(),
            },
        )
        return case


class NotificationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def create_if_absent(self, tenant_id: str, payload: dict) -> tuple[dict, bool]:
        existing = self.session.scalars(select(NotificationRecord).where(
            NotificationRecord.tenant_id == tenant_id,
            NotificationRecord.dedup_key == payload["dedup_key"],
        )).first()
        if existing:
            return _notification_to_dict(existing), False
        record = NotificationRecord(id=str(uuid4()), tenant_id=tenant_id, **payload)
        try:
            with self.session.begin_nested():
                self.session.add(record)
                self.session.flush()
        except IntegrityError:
            existing = self.session.scalars(select(NotificationRecord).where(
                NotificationRecord.tenant_id == tenant_id,
                NotificationRecord.dedup_key == payload["dedup_key"],
            )).first()
            if not existing:
                raise
            return _notification_to_dict(existing), False
        return _notification_to_dict(record), True

    def list(self, tenant_id: str, recipient_roles: tuple[str, ...] | None = None, recipient_subject: str | None = None, status: str | None = None, counterparty_id: str | None = None, limit: int = 100) -> list[dict]:
        statement = select(NotificationRecord).where(
            NotificationRecord.tenant_id == tenant_id
        ).order_by(NotificationRecord.created_at.desc(), NotificationRecord.id.desc()).limit(limit)
        if recipient_roles is not None:
            broadcast_scope = and_(
                NotificationRecord.recipient_subject.is_(None),
                NotificationRecord.recipient_role.in_(recipient_roles),
            )
            statement = statement.where(
                or_(
                    NotificationRecord.recipient_subject == recipient_subject,
                    broadcast_scope,
                )
                if recipient_subject
                else broadcast_scope
            )
        if status:
            statement = statement.where(NotificationRecord.status == status)
        if counterparty_id:
            statement = statement.where(NotificationRecord.counterparty_id == counterparty_id)
        return [_notification_to_dict(row) for row in self.session.scalars(statement).all()]

    def get(self, tenant_id: str, notification_id: str) -> dict | None:
        record = self.session.scalars(select(NotificationRecord).where(
            NotificationRecord.tenant_id == tenant_id,
            NotificationRecord.id == notification_id,
        )).first()
        return _notification_to_dict(record) if record else None

    def mark_read(self, tenant_id: str, notification_id: str, actor: str) -> dict | None:
        record = self.session.scalars(select(NotificationRecord).where(
            NotificationRecord.tenant_id == tenant_id,
            NotificationRecord.id == notification_id,
        )).first()
        if not record:
            return None
        if record.status == "unread":
            record.status = "read"
            record.read_at = datetime.now(timezone.utc)
            self.audit.append("notification", record.id, "notification_read", actor, {"tenant_id": tenant_id, "case_id": record.case_id, "recipient_role": record.recipient_role})
            self.session.commit()
            self.session.refresh(record)
        return _notification_to_dict(record)

    def commit(self) -> None:
        self.session.commit()


class CreditFacilityRepository:
    REVIEW_INTERVAL_DAYS = REVIEW_INTERVAL_DAYS
    MAX_CONTROL_EXTENSION_COUNT = 2
    MAX_CONTROL_EXTENSION_TOTAL_DAYS = 60

    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def commit(self) -> None:
        try:
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("授信台账落地发生并发冲突，请刷新后重试") from exc

    def rollback(self) -> None:
        self.session.rollback()

    def create_from_completed_case(self, tenant_id: str, case: dict, actor: str) -> dict | None:
        try:
            return self._create_from_completed_case(tenant_id, case, actor)
        except (IntegrityError, StaleDataError) as exc:
            # Activation can flush before commit (including the source balance
            # transfer). Roll back the approval, variance and successor together
            # when an intervening transaction changes the source version.
            self.session.rollback()
            raise ConcurrentUpdateError("授信落地或续授信余额承接发生并发冲突，请刷新台账和审批后重试") from exc

    def _create_from_completed_case(self, tenant_id: str, case: dict, actor: str) -> dict | None:
        if case.get("tenant_id") != tenant_id:
            raise ValueError("审批申请租户与当前租户不一致")
        strategy = case.get("data", {}).get("final_strategy", {})
        validate_final_strategy_values(strategy)
        if strategy.get("decision") == "拒绝" or strategy.get("access_strategy") in {"禁入", "不建议准入"}:
            return None
        existing = self.session.scalars(
            select(CreditFacilityRecord).where(
                CreditFacilityRecord.tenant_id == tenant_id,
                CreditFacilityRecord.case_id == case["case_id"],
            )
        ).first()
        if existing:
            return self._with_control_summary(existing)
        proposal = case.get("data", {}).get("credit_proposal", {})
        scoring = case.get("data", {}).get("scoring", {})
        suggested_limit = credit_amount(proposal.get("suggested_limit", 0), "建议额度", allow_zero=True)
        approved_limit = credit_amount(strategy.get("approved_limit", suggested_limit), "最终批准额度")
        application = case.get("data", {}).get("approval_submit", {})
        requested_limit = credit_amount(application.get("requested_limit"), "本次申请额度")
        if approved_limit > requested_limit:
            raise ValueError("最终批准额度不能高于本次申请额度，请下调额度并填写调整原因")
        payment_term_days = credit_days(strategy.get("approved_payment_term_days", proposal.get("suggested_payment_term_days", 0)), "最终批准账期")
        if approved_limit > suggested_limit:
            raise ValueError("最终批准额度不能高于模型建议额度，请退回额度建议环节重新评估")
        validity_days = credit_days(strategy.get("facility_validity_days", 365), "授信有效期", minimum=30, maximum=1825)
        source_facility_id = case.get("source_facility_id")
        source_facility = self.session.scalars(
            select(CreditFacilityRecord).where(
                CreditFacilityRecord.tenant_id == tenant_id,
                CreditFacilityRecord.id == source_facility_id,
            )
        ).first() if source_facility_id else None
        opening_balance = Decimal("0.00")
        if source_facility_id:
            if not source_facility:
                raise ValueError("续授信来源台账不存在，不能完成额度承接")
            if source_facility.counterparty_id != case["counterparty_id"]:
                raise ValueError("续授信来源台账与审批主体不一致")
            if source_facility.status == "closed":
                raise ValueError("续授信来源台账已关闭，不能重复承接")
            opening_balance = _money(source_facility.used_limit)
            if approved_limit < opening_balance:
                raise ValueError(f"最终批准额度不能低于需承接的已用余额 {float(opening_balance):.2f}")
        now = datetime.now(timezone.utc)
        monitoring_frequency = str(strategy.get("monitoring_frequency", "月度"))
        record = CreditFacilityRecord(
            id=str(uuid4()),
            tenant_id=tenant_id,
            case_id=case["case_id"],
            counterparty_id=case["counterparty_id"],
            counterparty_name=case["counterparty_name"],
            approved_limit=approved_limit,
            used_limit=opening_balance,
            opening_balance=opening_balance,
            supersedes_facility_id=source_facility_id,
            payment_term_days=payment_term_days,
            rating=str(scoring.get("rating", "-")),
            access_strategy=str(strategy.get("access_strategy", proposal.get("access_strategy", "人工复核"))),
            monitoring_frequency=monitoring_frequency,
            status="active",
            effective_at=now,
            expires_at=now + timedelta(days=validity_days),
            next_review_at=now + timedelta(days=self.REVIEW_INTERVAL_DAYS.get(monitoring_frequency, 30)),
        )
        self.session.add(record)
        self.session.flush()
        risk_disposition = strategy.get("renewal_risk_disposition", {})
        adopted_controls = list(risk_disposition.get("adopted_controls", []))
        control_due_at = now + timedelta(days=self.REVIEW_INTERVAL_DAYS.get(monitoring_frequency, 30))
        for sequence, measure in enumerate(adopted_controls, start=1):
            condition = FacilityControlConditionRecord(
                id=str(uuid4()),
                tenant_id=tenant_id,
                facility_id=record.id,
                source_case_id=case["case_id"],
                source_review_hash=str(risk_disposition.get("risk_review_hash") or ""),
                sequence=sequence,
                measure=str(measure),
                owner_role="risk_manager",
                status="pending",
                due_at=control_due_at,
            )
            self.session.add(condition)
            self.audit.append(
                "facility_control_condition",
                condition.id,
                "facility_control_condition_created",
                actor,
                {
                    "tenant_id": tenant_id,
                    "facility_id": record.id,
                    "source_case_id": case["case_id"],
                    "sequence": sequence,
                    "measure": str(measure),
                    "due_at": control_due_at.isoformat(),
                },
            )
        if source_facility:
            source_facility.used_limit = Decimal("0.00")
            source_facility.status = "closed"
            self.session.flush()
            resolved_utilization_alert_ids = self._resolve_alerts(
                tenant_id, source_facility.id, "high_utilization", actor,
                note=f"已用余额已承接至新授信 {record.id}；此闭环仅适用于原台账使用率预警，不表示企业风险已解除",
            )
            self.audit.append(
                "credit_facility",
                source_facility.id,
                "credit_facility_superseded",
                actor,
                {
                    "tenant_id": tenant_id,
                    "successor_facility_id": record.id,
                    "renewal_case_id": case["case_id"],
                    "transferred_balance": float(opening_balance),
                    "resolved_utilization_alert_ids": resolved_utilization_alert_ids,
                },
            )
        utilization_alert_opened = self._ensure_utilization_alert(record)
        self.audit.append(
            "credit_facility",
            record.id,
            "credit_facility_activated",
            actor,
            {
                "tenant_id": tenant_id,
                "case_id": record.case_id,
                "approved_limit": float(approved_limit),
                "payment_term_days": payment_term_days,
                "expires_at": record.expires_at.isoformat(),
                "rating": record.rating,
                "supersedes_facility_id": source_facility_id,
                "opening_balance": float(opening_balance),
                "control_condition_count": len(adopted_controls),
                "utilization_alert_opened": utilization_alert_opened,
            },
        )
        return self._with_control_summary(record)

    def list(self, tenant_id: str, counterparty_id: str | None = None) -> list[dict]:
        statement = (
            select(CreditFacilityRecord)
            .where(CreditFacilityRecord.tenant_id == tenant_id)
            .order_by(CreditFacilityRecord.created_at.desc(), CreditFacilityRecord.id.desc())
        )
        if counterparty_id:
            statement = statement.where(CreditFacilityRecord.counterparty_id == counterparty_id)
        records = list(self.session.scalars(statement).all())
        controls_by_facility: dict[str, list[FacilityControlConditionRecord]] = {record.id: [] for record in records}
        if records:
            controls = self.session.scalars(
                select(FacilityControlConditionRecord).where(
                    FacilityControlConditionRecord.tenant_id == tenant_id,
                    FacilityControlConditionRecord.facility_id.in_(controls_by_facility)
                )
            ).all()
            for control in controls:
                controls_by_facility[control.facility_id].append(control)
        return [self._with_control_summary(record, controls_by_facility[record.id]) for record in records]

    def get(self, tenant_id: str, facility_id: str) -> dict | None:
        record = self.session.scalars(
            select(CreditFacilityRecord).where(
                CreditFacilityRecord.tenant_id == tenant_id,
                CreditFacilityRecord.id == facility_id,
            )
        ).first()
        return self._with_control_summary(record) if record else None

    def list_control_conditions(self, tenant_id: str, facility_id: str) -> list[dict]:
        statement = (
            select(FacilityControlConditionRecord)
            .where(
                FacilityControlConditionRecord.tenant_id == tenant_id,
                FacilityControlConditionRecord.facility_id == facility_id,
            )
            .order_by(FacilityControlConditionRecord.sequence, FacilityControlConditionRecord.created_at)
        )
        conditions = list(self.session.scalars(statement).all())
        extensions_by_condition: dict[str, list[FacilityControlExtensionRecord]] = {condition.id: [] for condition in conditions}
        if conditions:
            extensions = self.session.scalars(
                select(FacilityControlExtensionRecord)
                .where(
                    FacilityControlExtensionRecord.tenant_id == tenant_id,
                    FacilityControlExtensionRecord.condition_id.in_(extensions_by_condition),
                )
                .order_by(FacilityControlExtensionRecord.requested_at.desc(), FacilityControlExtensionRecord.id.desc())
            ).all()
            for extension in extensions:
                extensions_by_condition[extension.condition_id].append(extension)
        return [_facility_control_condition_to_dict(record, extensions_by_condition[record.id]) for record in conditions]

    def request_control_extension(
        self,
        tenant_id: str,
        facility_id: str,
        condition_id: str,
        expected_condition_version: int,
        extension_days: int,
        reason: str,
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        try:
            return self._request_control_extension(tenant_id, facility_id, condition_id, expected_condition_version,
                                                   extension_days, reason, actor_subject, actor_name)
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("延期申请发生并发冲突，请刷新控制条件后重试") from exc

    def _request_control_extension(
        self,
        tenant_id: str,
        facility_id: str,
        condition_id: str,
        expected_condition_version: int,
        extension_days: int,
        reason: str,
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        condition = self.session.scalars(
            select(FacilityControlConditionRecord).where(
                FacilityControlConditionRecord.tenant_id == tenant_id,
                FacilityControlConditionRecord.id == condition_id,
            )
        ).first()
        if not condition or condition.facility_id != facility_id:
            raise LookupError("授信控制条件不存在")
        if condition.row_version != expected_condition_version:
            raise ConcurrentUpdateError(f"控制条件版本已变化，当前版本为 {condition.row_version}")
        if condition.status != "pending":
            raise ValueError("只有待落实的控制条件可以申请延期")
        history = list(
            self.session.scalars(
                select(FacilityControlExtensionRecord).where(
                    FacilityControlExtensionRecord.tenant_id == tenant_id,
                    FacilityControlExtensionRecord.condition_id == condition_id,
                )
            ).all()
        )
        if any(item.status == "pending" for item in history):
            raise ValueError("该控制条件已有待审批延期申请")
        approved = [item for item in history if item.status == "approved"]
        if len(approved) >= self.MAX_CONTROL_EXTENSION_COUNT:
            raise ValueError(f"单项控制条件最多允许延期 {self.MAX_CONTROL_EXTENSION_COUNT} 次")
        approved_days = sum(item.extension_days for item in approved)
        if approved_days + extension_days > self.MAX_CONTROL_EXTENSION_TOTAL_DAYS:
            raise ValueError(f"单项控制条件累计延期不能超过 {self.MAX_CONTROL_EXTENSION_TOTAL_DAYS} 天")
        now = datetime.now(timezone.utc)
        previous_due_at = _as_utc(condition.due_at)
        proposed_due_at = previous_due_at + timedelta(days=extension_days)
        if proposed_due_at <= now:
            raise ValueError("延期后的截止时间必须晚于当前时间，请增加延期天数或立即完成控制条件")
        extension = FacilityControlExtensionRecord(
            id=str(uuid4()),
            tenant_id=tenant_id,
            condition_id=condition.id,
            facility_id=facility_id,
            extension_days=extension_days,
            previous_due_at=previous_due_at,
            proposed_due_at=proposed_due_at,
            reason=reason,
            status="pending",
            requested_by=actor_subject,
            requested_by_name=actor_name,
            requested_at=now,
        )
        # A pending extension belongs to the condition's aggregate. Touch its
        # optimistic version so completion cannot miss a concurrent insertion
        # after it has already read the list of pending extensions.
        condition.row_version += 1
        self.session.add(extension)
        self.session.flush()
        facility = self.session.scalars(
            select(CreditFacilityRecord).where(
                CreditFacilityRecord.tenant_id == tenant_id,
                CreditFacilityRecord.id == facility_id,
            )
        ).first()
        if not facility:
            raise LookupError("授信台账不存在")
        NotificationRepository(self.session).create_if_absent(
            tenant_id,
            {
                "case_id": facility.case_id,
                "counterparty_id": facility.counterparty_id,
                "recipient_role": "approver",
                "category": "facility_control",
                "level": "extension",
                "severity": "warning",
                "title": "控制条件延期申请待审批",
                "message": f"{facility.counterparty_name} 的控制条件申请延期 {extension_days} 天，请独立复核业务依据。",
                "action_json": {"page": "facilities", "case_id": facility.case_id, "facility_id": facility.id, "condition_id": condition.id},
                "dedup_key": f"control-extension-request:{extension.id}:approver",
                "status": "unread",
            }
        )
        self.audit.append(
            "facility_control_condition",
            condition.id,
            "facility_control_extension_requested",
            actor_name,
            {
                "tenant_id": tenant_id,
                "extension_id": extension.id,
                "extension_days": extension_days,
                "previous_due_at": previous_due_at.isoformat(),
                "proposed_due_at": proposed_due_at.isoformat(),
                "reason": reason,
            },
        )
        self.session.commit()
        self.session.refresh(extension)
        return _facility_control_extension_to_dict(extension)

    def review_control_extension(
        self,
        tenant_id: str,
        facility_id: str,
        condition_id: str,
        extension_id: str,
        expected_extension_version: int,
        expected_condition_version: int,
        decision: str,
        comment: str,
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        try:
            return self._review_control_extension(tenant_id, facility_id, condition_id, extension_id,
                expected_extension_version, expected_condition_version, decision, comment, actor_subject, actor_name)
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("延期审批发生并发冲突，请刷新控制条件与延期申请后重试") from exc

    def _review_control_extension(
        self,
        tenant_id: str,
        facility_id: str,
        condition_id: str,
        extension_id: str,
        expected_extension_version: int,
        expected_condition_version: int,
        decision: str,
        comment: str,
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        extension = self.session.scalars(
            select(FacilityControlExtensionRecord).where(
                FacilityControlExtensionRecord.tenant_id == tenant_id,
                FacilityControlExtensionRecord.id == extension_id,
            )
        ).first()
        condition = self.session.scalars(
            select(FacilityControlConditionRecord).where(
                FacilityControlConditionRecord.tenant_id == tenant_id,
                FacilityControlConditionRecord.id == condition_id,
            )
        ).first()
        if not extension or extension.condition_id != condition_id or extension.facility_id != facility_id:
            raise LookupError("控制条件延期申请不存在")
        if not condition or condition.facility_id != facility_id:
            raise LookupError("授信控制条件不存在")
        if extension.row_version != expected_extension_version:
            raise ConcurrentUpdateError(f"延期申请版本已变化，当前版本为 {extension.row_version}")
        if condition.row_version != expected_condition_version:
            raise ConcurrentUpdateError(f"控制条件版本已变化，当前版本为 {condition.row_version}")
        if extension.status != "pending":
            raise ValueError("延期申请已经完成审批")
        if extension.requested_by == actor_subject:
            raise ValueError("延期申请人与审批人必须分离")
        if condition.status != "pending":
            raise ValueError("控制条件已完成，不能继续审批延期")
        alert = self.session.scalars(
            select(FacilityAlertRecord).where(
                FacilityAlertRecord.tenant_id == tenant_id,
                FacilityAlertRecord.id == condition.linked_alert_id,
            )
        ).first() if condition.linked_alert_id else None
        now = datetime.now(timezone.utc)
        if decision == "approve":
            if _as_utc(condition.due_at) != _as_utc(extension.previous_due_at):
                raise ConcurrentUpdateError("控制条件截止时间已变化，请重新提交延期申请")
            if _as_utc(extension.proposed_due_at) <= now:
                raise ValueError("申请的新截止时间已经过期，不能批准")
            condition.due_at = extension.proposed_due_at
            condition.escalation_level = 0
            condition.escalation_role = None
            condition.escalated_at = None
            if alert and alert.status != "resolved":
                alert.status = "resolved"
                alert.disposition_action = "extension_approved"
                alert.disposition_note = f"延期申请已批准，新截止时间 {extension.proposed_due_at.isoformat()}"
                alert.resolved_at = now
                alert.resolved_by = actor_name
        extension.status = "approved" if decision == "approve" else "rejected"
        extension.reviewed_by = actor_subject
        extension.reviewed_by_name = actor_name
        extension.reviewed_at = now
        extension.review_comment = comment
        # Rejection also changes the aggregate's pending workflow, even though
        # its deadline stays unchanged. Require the caller's condition version.
        condition.row_version += 1
        self.session.flush()
        pending_notice = self.session.scalars(select(NotificationRecord).where(
            NotificationRecord.tenant_id == tenant_id,
            NotificationRecord.dedup_key == f"control-extension-request:{extension.id}:approver",
        )).first()
        if pending_notice and pending_notice.status == "unread":
            pending_notice.status = "read"
            pending_notice.read_at = now
        facility = self.session.scalars(
            select(CreditFacilityRecord).where(
                CreditFacilityRecord.tenant_id == tenant_id,
                CreditFacilityRecord.id == facility_id,
            )
        ).first()
        if not facility:
            raise LookupError("授信台账不存在")
        NotificationRepository(self.session).create_if_absent(
            tenant_id,
            {
                "case_id": facility.case_id,
                "counterparty_id": facility.counterparty_id,
                "recipient_role": "personal",
                "recipient_subject": extension.requested_by,
                "category": "facility_control",
                "level": "extension",
                "severity": "info" if decision == "approve" else "warning",
                "title": "控制条件延期已批准" if decision == "approve" else "控制条件延期被驳回",
                "message": f"控制条件延期申请已{'批准' if decision == 'approve' else '驳回'}。审批意见：{comment}",
                "action_json": {"page": "facilities", "case_id": facility.case_id, "facility_id": facility.id, "condition_id": condition.id},
                "dedup_key": f"control-extension-review:{extension.id}:{decision}:{extension.requested_by}",
                "status": "unread",
            }
        )
        self.audit.append(
            "facility_control_condition",
            condition.id,
            "facility_control_extension_approved" if decision == "approve" else "facility_control_extension_rejected",
            actor_name,
            {
                "tenant_id": tenant_id,
                "extension_id": extension.id,
                "extension_days": extension.extension_days,
                "new_due_at": extension.proposed_due_at.isoformat() if decision == "approve" else None,
                "comment": comment,
                "requested_by": extension.requested_by,
            },
        )
        self.session.commit()
        return {
            "extension": _facility_control_extension_to_dict(extension),
            "condition": _facility_control_condition_to_dict(
                condition,
                list(
                    self.session.scalars(
                        select(FacilityControlExtensionRecord)
                        .where(
                            FacilityControlExtensionRecord.tenant_id == tenant_id,
                            FacilityControlExtensionRecord.condition_id == condition.id,
                        )
                        .order_by(FacilityControlExtensionRecord.requested_at.desc(), FacilityControlExtensionRecord.id.desc())
                    ).all()
                ),
            ),
        }

    def complete_control_condition(self, tenant_id: str, facility_id: str, condition_id: str, expected_row_version: int, actor: str, conclusion: str) -> dict:
        try:
            return self._complete_control_condition(tenant_id, facility_id, condition_id, expected_row_version, actor, conclusion)
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("控制条件完成发生并发冲突，请刷新条件、预警与延期申请后重试") from exc

    def _complete_control_condition(self, tenant_id: str, facility_id: str, condition_id: str, expected_row_version: int, actor: str, conclusion: str) -> dict:
        condition = self.session.scalars(
            select(FacilityControlConditionRecord).where(
                FacilityControlConditionRecord.tenant_id == tenant_id,
                FacilityControlConditionRecord.id == condition_id,
            )
        ).first()
        if not condition or condition.facility_id != facility_id:
            raise LookupError("授信控制条件不存在")
        if condition.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"控制条件版本已变化，当前版本为 {condition.row_version}")
        if condition.status == "completed":
            raise ValueError("该控制条件已经完成")
        condition.status = "completed"
        condition.completion_note = conclusion
        condition.completed_by = actor
        condition.completed_at = datetime.now(timezone.utc)
        with self.session.no_autoflush:
            pending_extensions = list(
                self.session.scalars(
                    select(FacilityControlExtensionRecord).where(
                        FacilityControlExtensionRecord.tenant_id == tenant_id,
                        FacilityControlExtensionRecord.condition_id == condition.id,
                        FacilityControlExtensionRecord.status == "pending",
                    )
                ).all()
            )
        for extension in pending_extensions:
            extension.status = "cancelled"
            extension.reviewed_by_name = actor
            extension.reviewed_at = condition.completed_at
            extension.review_comment = "控制条件已完成，延期申请自动取消"
        self.session.flush()
        for extension in pending_extensions:
            pending_notice = self.session.scalars(
                select(NotificationRecord).where(
                    NotificationRecord.tenant_id == tenant_id,
                    NotificationRecord.dedup_key == f"control-extension-request:{extension.id}:approver"
                )
            ).first()
            if pending_notice and pending_notice.status == "unread":
                pending_notice.status = "read"
                pending_notice.read_at = condition.completed_at
        if pending_extensions:
            facility = self.session.scalars(
                select(CreditFacilityRecord).where(
                    CreditFacilityRecord.tenant_id == tenant_id,
                    CreditFacilityRecord.id == facility_id,
                )
            ).first()
            if facility:
                NotificationRepository(self.session).create_if_absent(
                    tenant_id,
                    {
                        "case_id": facility.case_id,
                        "counterparty_id": facility.counterparty_id,
                        "recipient_role": "approver",
                        "category": "facility_control",
                        "level": "completed",
                        "severity": "info",
                        "title": "控制条件延期申请已自动取消",
                        "message": f"{facility.counterparty_name} 的控制条件已提前完成，关联延期申请无需继续审批。",
                        "action_json": {"page": "facilities", "case_id": facility.case_id, "facility_id": facility.id, "condition_id": condition.id},
                        "dedup_key": f"control-extension-cancelled:{condition.id}:{condition.completed_at.isoformat()}:approver",
                        "status": "unread",
                    }
                )
        if condition.linked_alert_id:
            alert = self.session.scalars(
                select(FacilityAlertRecord).where(
                    FacilityAlertRecord.tenant_id == tenant_id,
                    FacilityAlertRecord.id == condition.linked_alert_id,
                )
            ).first()
            if alert and alert.status != "resolved":
                alert.status = "resolved"
                alert.disposition_action = "condition_completed"
                alert.disposition_note = f"控制条件已由 {actor} 完成：{conclusion}"
                alert.resolved_at = condition.completed_at
                alert.resolved_by = actor
        self.audit.append(
            "facility_control_condition",
            condition.id,
            "facility_control_condition_completed",
            actor,
            {
                "tenant_id": tenant_id,
                "facility_id": facility_id,
                "source_case_id": condition.source_case_id,
                "measure": condition.measure,
                "conclusion": conclusion,
                "escalation_level": condition.escalation_level,
                "linked_alert_id": condition.linked_alert_id,
                "cancelled_extension_ids": [item.id for item in pending_extensions],
            },
        )
        self.session.commit()
        self.session.refresh(condition)
        return _facility_control_condition_to_dict(condition)

    def _with_control_summary(
        self,
        record: CreditFacilityRecord,
        controls: list[FacilityControlConditionRecord] | None = None,
    ) -> dict:
        if controls is None:
            controls = list(
                self.session.scalars(
                    select(FacilityControlConditionRecord).where(
                        FacilityControlConditionRecord.tenant_id == record.tenant_id,
                        FacilityControlConditionRecord.facility_id == record.id,
                    )
                ).all()
            )
        return {
            **_facility_to_dict(record),
            "control_condition_count": len(controls),
            "pending_control_count": sum(item.status == "pending" for item in controls),
            "overdue_control_count": sum(_control_condition_sla(item)["sla_status"] == "overdue" for item in controls),
            "critical_control_count": sum(item.status == "pending" and item.escalation_level >= 2 for item in controls),
        }

    def list_transactions(self, tenant_id: str, facility_id: str) -> list[dict]:
        statement = select(CreditUsageRecord).where(
            CreditUsageRecord.tenant_id == tenant_id,
            CreditUsageRecord.facility_id == facility_id,
        ).order_by(CreditUsageRecord.occurred_at.desc(), CreditUsageRecord.id.desc())
        return [_usage_to_dict(record) for record in self.session.scalars(statement).all()]

    def list_risk_events(self, tenant_id: str, facility_id: str | None = None, counterparty_id: str | None = None) -> list[dict]:
        statement = select(RiskEventRecord, CreditFacilityRecord).join(CreditFacilityRecord, CreditFacilityRecord.id == RiskEventRecord.facility_id).where(
            RiskEventRecord.tenant_id == tenant_id,
            CreditFacilityRecord.tenant_id == tenant_id,
        ).order_by(RiskEventRecord.occurred_at.desc(), RiskEventRecord.id.desc())
        if facility_id:
            statement = statement.where(RiskEventRecord.facility_id == facility_id)
        if counterparty_id:
            statement = statement.where(CreditFacilityRecord.counterparty_id == counterparty_id)
        return [{**_risk_event_to_dict(event), "counterparty_id": facility.counterparty_id, "counterparty_name": facility.counterparty_name} for event, facility in self.session.execute(statement).all()]

    def create_risk_event(self, tenant_id: str, facility_id: str, payload: dict, actor: str) -> dict:
        try:
            return self._create_risk_event(tenant_id, facility_id, payload, actor)
        except (IntegrityError, StaleDataError) as exc:
            # Event insertion, alert creation and audit append can all flush
            # before commit. Roll back the complete attempt before looking up
            # a concurrent receipt; never replay a different event's content.
            self.session.rollback()
            raced = self.session.scalars(select(RiskEventRecord).where(
                RiskEventRecord.tenant_id == tenant_id,
                RiskEventRecord.source == payload["source"],
                RiskEventRecord.external_event_id == payload["external_event_id"],
            )).first()
            if raced and _risk_event_matches(raced, facility_id, payload):
                raced_alert = self.session.scalars(select(FacilityAlertRecord).where(
                    FacilityAlertRecord.tenant_id == tenant_id,
                    FacilityAlertRecord.id == raced.linked_alert_id,
                )).first() if raced.linked_alert_id else None
                return {"risk_event": _risk_event_to_dict(raced), "alert": _alert_to_dict(raced_alert) if raced_alert else None, "idempotent": True}
            raise ConcurrentUpdateError("风险事件接入发生并发冲突，请刷新后重试") from exc

    def shared_risk_event_alerts(self, tenant_id: str, limit: int = 100, after: str | None = None) -> dict:
        event_count = func.count(RiskEventRecord.id)
        conditions = [RiskEventRecord.tenant_id == tenant_id, RiskEventRecord.linked_alert_id.is_not(None)]
        if after is not None:
            conditions.append(RiskEventRecord.linked_alert_id > after)
        rows = self.session.execute(
            select(RiskEventRecord.linked_alert_id, event_count.label("event_count"))
            .where(*conditions)
            .group_by(RiskEventRecord.linked_alert_id)
            .having(event_count > 1)
            .order_by(RiskEventRecord.linked_alert_id)
            .limit(limit + 1)
        ).all()
        return {
            "items": [{"alert_id": row.linked_alert_id, "event_count": row.event_count} for row in rows[:limit]],
            "limit": limit,
            "truncated": len(rows) > limit,
            "next_cursor": rows[limit - 1].linked_alert_id if len(rows) > limit else None,
        }

    def _create_risk_event(self, tenant_id: str, facility_id: str, payload: dict, actor: str) -> dict:
        occurred_at = _as_utc(payload["occurred_at"])
        if occurred_at > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("风险事件发生时间不能晚于当前时间 5 分钟以上")
        if len(json.dumps(payload.get("payload", {}), ensure_ascii=False, default=str).encode("utf-8")) > 32768:
            raise ValueError("风险事件原始载荷不能超过 32KB")
        existing = self.session.scalars(select(RiskEventRecord).where(
            RiskEventRecord.tenant_id == tenant_id,
            RiskEventRecord.source == payload["source"],
            RiskEventRecord.external_event_id == payload["external_event_id"],
        )).first()
        if existing:
            if not _risk_event_matches(existing, facility_id, payload):
                raise ValueError("外部事件编号已被不同风险事件使用")
            alert = self.session.scalars(select(FacilityAlertRecord).where(
                FacilityAlertRecord.tenant_id == tenant_id,
                FacilityAlertRecord.id == existing.linked_alert_id,
            )).first() if existing.linked_alert_id else None
            return {"risk_event": _risk_event_to_dict(existing), "alert": _alert_to_dict(alert) if alert else None, "idempotent": True}
        facility = self.session.scalars(select(CreditFacilityRecord).where(
            CreditFacilityRecord.tenant_id == tenant_id,
            CreditFacilityRecord.id == facility_id,
        )).first()
        if not facility:
            raise LookupError("授信台账不存在")
        event = RiskEventRecord(
            id=str(uuid4()),
            tenant_id=tenant_id,
            facility_id=facility_id,
            external_event_id=payload["external_event_id"],
            event_type=payload["event_type"],
            source=payload["source"],
            severity=payload["severity"],
            occurred_at=occurred_at,
            title=payload["title"],
            description=payload["description"],
            event_payload=deepcopy(payload.get("payload", {})),
            status="active",
            created_by=actor,
        )
        self.session.add(event)
        self.session.flush()
        dedup_key = f"risk_event_v2:{event.id}"
        self._ensure_alert(facility, f"risk_event:{event.event_type}", event.severity, event.title, event.description, dedup_key)
        self.session.flush()
        alert = self.session.scalars(select(FacilityAlertRecord).where(
            FacilityAlertRecord.tenant_id == tenant_id,
            FacilityAlertRecord.dedup_key == dedup_key,
        )).first()
        event.linked_alert_id = alert.id if alert else None
        self.audit.append("credit_facility", facility.id, "risk_event_ingested", actor, {"tenant_id": tenant_id, "risk_event_id": event.id, "external_event_id": event.external_event_id, "event_type": event.event_type, "source": event.source, "severity": event.severity, "alert_id": event.linked_alert_id})
        self.session.commit()
        self.session.refresh(event)
        if alert:
            self.session.refresh(alert)
        return {"risk_event": _risk_event_to_dict(event), "alert": _alert_to_dict(alert) if alert else None, "idempotent": False}

    def transact(self, tenant_id: str, facility_id: str, transaction_ref: str, transaction_type: str, amount: float, expected_row_version: int, actor: str, reason: str) -> dict:
        existing = self.session.scalars(select(CreditUsageRecord).where(
            CreditUsageRecord.tenant_id == tenant_id,
            CreditUsageRecord.transaction_ref == transaction_ref,
        )).first()
        rounded_amount = credit_amount(amount, "交易金额")
        if existing:
            if existing.facility_id != facility_id or existing.transaction_type != transaction_type or _money(existing.amount) != rounded_amount:
                raise ValueError("交易参考号已被其他额度交易使用")
            return {"facility": self.get(tenant_id, facility_id), "transaction": _usage_to_dict(existing), "idempotent": True}
        facility = self.session.scalars(select(CreditFacilityRecord).where(
            CreditFacilityRecord.tenant_id == tenant_id,
            CreditFacilityRecord.id == facility_id,
        )).first()
        if not facility:
            raise LookupError("授信台账不存在")
        if facility.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"授信台账版本已变化，当前版本为 {facility.row_version}")
        now = datetime.now(timezone.utc)
        if facility.status not in {"active", "frozen", "expired"}:
            raise ValueError("当前授信已关闭或状态无效，不能新增额度交易")
        if rounded_amount <= 0:
            raise ValueError("交易金额必须大于 0")
        if transaction_type == "drawdown":
            if facility.status != "active" or _as_utc(facility.expires_at) <= now:
                raise ValueError("当前授信已失效或被冻结，禁止新增额度占用；存量余额仍可回款")
            if rounded_amount > _money(facility.approved_limit - facility.used_limit):
                raise ValueError("额度占用超过当前可用额度")
            facility.used_limit = _money(facility.used_limit + rounded_amount)
        elif transaction_type == "repayment":
            if rounded_amount > _money(facility.used_limit):
                raise ValueError("归还金额不能超过已用额度")
            facility.used_limit = _money(facility.used_limit - rounded_amount)
        else:
            raise ValueError("不支持的额度交易类型")
        transaction = CreditUsageRecord(id=str(uuid4()), tenant_id=tenant_id, facility_id=facility.id, transaction_ref=transaction_ref, transaction_type=transaction_type, amount=rounded_amount, balance_after=facility.used_limit, occurred_at=now, actor=actor, reason=reason)
        self.session.add(transaction)
        try:
            # Audit append flushes pending writes before commit. Handle races
            # across the complete transaction, including alert side effects.
            self.audit.append("credit_facility", facility.id, f"credit_{transaction_type}", actor, {"tenant_id": tenant_id, "transaction_id": transaction.id, "transaction_ref": transaction_ref, "amount": float(rounded_amount), "balance_after": float(facility.used_limit), "reason": reason})
            if facility.approved_limit > 0 and facility.used_limit / facility.approved_limit >= Decimal("0.90"):
                self._ensure_utilization_alert(facility)
            else:
                self._resolve_alerts(tenant_id, facility.id, "high_utilization", actor)
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raced = self.session.scalars(select(CreditUsageRecord).where(
                CreditUsageRecord.tenant_id == tenant_id,
                CreditUsageRecord.transaction_ref == transaction_ref,
            )).first()
            if raced and raced.facility_id == facility_id and raced.transaction_type == transaction_type and _money(raced.amount) == rounded_amount:
                return {"facility": self.get(tenant_id, facility_id), "transaction": _usage_to_dict(raced), "idempotent": True}
            raise ConcurrentUpdateError("额度交易发生并发冲突，请刷新后重试") from exc
        self.session.refresh(facility)
        self.session.refresh(transaction)
        return {"facility": self._with_control_summary(facility), "transaction": _usage_to_dict(transaction), "idempotent": False}

    def review(self, tenant_id: str, facility_id: str, expected_row_version: int, rating: str, next_review_days: int, actor: str, conclusion: str) -> dict:
        facility = self.session.scalars(select(CreditFacilityRecord).where(
            CreditFacilityRecord.tenant_id == tenant_id,
            CreditFacilityRecord.id == facility_id,
        )).first()
        if not facility:
            raise LookupError("授信台账不存在")
        if facility.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"授信台账版本已变化，当前版本为 {facility.row_version}")
        if facility.status != "active":
            raise ValueError("只有生效中的授信可以执行贷后复评")
        now = datetime.now(timezone.utc)
        try:
            facility.rating = rating
            facility.last_review_at = now
            facility.next_review_at = now + timedelta(days=next_review_days)
            self._resolve_alerts(tenant_id, facility.id, "review_due", actor)
            self.audit.append("credit_facility", facility.id, "post_credit_review_completed", actor, {"tenant_id": tenant_id, "rating": rating, "next_review_at": facility.next_review_at.isoformat(), "conclusion": conclusion})
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("贷后复评发生并发冲突，请刷新后重试") from exc
        self.session.refresh(facility)
        return self._with_control_summary(facility)

    def control(self, tenant_id: str, facility_id: str, expected_row_version: int, action: str, target_limit: float | None, actor: str, reason: str) -> dict:
        facility = self.session.scalars(select(CreditFacilityRecord).where(
            CreditFacilityRecord.tenant_id == tenant_id,
            CreditFacilityRecord.id == facility_id,
        )).first()
        if not facility:
            raise LookupError("授信台账不存在")
        if facility.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"授信台账版本已变化，当前版本为 {facility.row_version}")
        try:
            self._apply_control(facility, action, target_limit, actor, reason)
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("授信控制发生并发冲突，请刷新后重试") from exc
        self.session.refresh(facility)
        return self._with_control_summary(facility)

    def dispose_alert(self, tenant_id: str, alert_id: str, expected_alert_version: int, expected_facility_version: int, action: str, target_limit: float | None, actor: str, conclusion: str) -> dict:
        try:
            return self._dispose_alert(tenant_id, alert_id, expected_alert_version, expected_facility_version, action, target_limit, actor, conclusion)
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("预警处置发生并发冲突，请刷新后重试") from exc

    def _dispose_alert(self, tenant_id: str, alert_id: str, expected_alert_version: int, expected_facility_version: int, action: str, target_limit: float | None, actor: str, conclusion: str) -> dict:
        alert = self.session.scalars(select(FacilityAlertRecord).where(
            FacilityAlertRecord.tenant_id == tenant_id,
            FacilityAlertRecord.id == alert_id,
        )).first()
        if not alert:
            raise LookupError("贷后预警不存在")
        if alert.row_version != expected_alert_version:
            raise ConcurrentUpdateError(f"预警版本已变化，当前版本为 {alert.row_version}")
        if alert.status == "resolved":
            raise ValueError("贷后预警已经闭环")
        if alert.alert_type == "control_condition_overdue":
            condition_id = alert.dedup_key.removeprefix("control-condition:")
            pending_condition = self.session.scalars(select(FacilityControlConditionRecord).where(
                FacilityControlConditionRecord.tenant_id == tenant_id,
                FacilityControlConditionRecord.id == condition_id,
            )).first()
            if pending_condition and pending_condition.status == "pending":
                raise ValueError("控制条件逾期预警不能独立关闭，请先在执行台账完成对应控制条件")
        facility = self.session.scalars(select(CreditFacilityRecord).where(
            CreditFacilityRecord.tenant_id == tenant_id,
            CreditFacilityRecord.id == alert.facility_id,
        )).first()
        if not facility:
            raise LookupError("授信台账不存在")
        if facility.row_version != expected_facility_version:
            raise ConcurrentUpdateError(f"授信台账版本已变化，当前版本为 {facility.row_version}")
        if action != "monitor":
            self._apply_control(facility, action, target_limit, actor, conclusion)
        now = datetime.now(timezone.utc)
        alert.status = "resolved"
        alert.disposition_action = action
        alert.disposition_note = conclusion
        alert.resolved_at = now
        alert.resolved_by = actor
        linked_events = self.session.scalars(select(RiskEventRecord).where(
            RiskEventRecord.tenant_id == tenant_id,
            RiskEventRecord.linked_alert_id == alert.id,
            RiskEventRecord.status == "active",
        )).all()
        for event in linked_events:
            event.status = "resolved"
            event.resolved_at = now
        self.audit.append("credit_facility", facility.id, "facility_alert_disposed", actor, {"tenant_id": tenant_id, "alert_id": alert.id, "action": action, "target_limit": target_limit, "conclusion": conclusion, "risk_event_ids": [event.id for event in linked_events]})
        self.session.commit()
        self.session.refresh(alert)
        self.session.refresh(facility)
        return {"alert": _alert_to_dict(alert), "facility": self._with_control_summary(facility)}

    def scan(self, tenant_id: str, actor: str, now: datetime | None = None, commit: bool = True) -> dict:
        return self._scan(tenant_id, actor, now=now, commit=commit)

    def scan_all_tenants(self, actor: str, now: datetime | None = None, commit: bool = True) -> dict:
        return self._scan(None, actor, now=now, commit=commit)

    def _scan(self, tenant_id: str | None, actor: str, now: datetime | None = None, commit: bool = True) -> dict:
        try:
            return self._execute_scan(tenant_id, actor, now=now, commit=commit)
        except (IntegrityError, StaleDataError) as exc:
            # SLA orchestration owns the surrounding transaction when commit
            # is false, including work performed before this repository call.
            if commit:
                self.session.rollback()
            raise ConcurrentUpdateError("贷后扫描期间授信或控制条件已变化，本次扫描未完成，请刷新后重新扫描") from exc

    def _execute_scan(self, tenant_id: str | None, actor: str, now: datetime | None = None, commit: bool = True) -> dict:
        scan_time = _as_utc(now or datetime.now(timezone.utc))
        facility_filters = [CreditFacilityRecord.status == "active"]
        if tenant_id is not None:
            facility_filters.append(CreditFacilityRecord.tenant_id == tenant_id)
        facilities = self.session.scalars(select(CreditFacilityRecord).where(*facility_filters)).all()
        opened = 0
        expired = 0
        for facility in facilities:
            observed_facility_version = facility.row_version
            previously_opened = opened
            expires_at = _as_utc(facility.expires_at)
            if expires_at <= scan_time:
                facility.status = "expired"
                expired += 1
                opened += int(self._ensure_alert(facility, "expired", "critical", "授信已经到期", f"授信已于 {expires_at.date().isoformat()} 到期，禁止继续用信。", f"expired:{facility.id}:{expires_at.date().isoformat()}"))
                continue
            elif expires_at <= scan_time + timedelta(days=30):
                opened += int(self._ensure_alert(facility, "expiring", "warning", "授信即将到期", f"授信将在 {expires_at.date().isoformat()} 到期，请及时续评。", f"expiring:{facility.id}:{expires_at.date().isoformat()}"))
            if _as_utc(facility.next_review_at) <= scan_time:
                opened += int(self._ensure_alert(facility, "review_due", "warning", "贷后复评已到期", f"计划复评时间为 {_as_utc(facility.next_review_at).date().isoformat()}。", f"review:{facility.id}:{_as_utc(facility.next_review_at).isoformat()}"))
            opened += int(self._ensure_utilization_alert(facility))
            if opened > previously_opened and facility.row_version == observed_facility_version:
                # New/reopened alerts depend on this balance/lifecycle/review
                # snapshot even when the scan changes no facility fields.
                # Guard it against repayment, review, renewal and closure.
                facility.row_version += 1
        condition_filters = [
            FacilityControlConditionRecord.status == "pending",
            FacilityControlConditionRecord.due_at <= scan_time,
        ]
        if tenant_id is not None:
            condition_filters.append(FacilityControlConditionRecord.tenant_id == tenant_id)
        overdue_conditions = list(
            self.session.scalars(select(FacilityControlConditionRecord).where(*condition_filters)).all()
        )
        condition_alerts_opened = 0
        conditions_escalated = 0
        condition_notifications_created = 0
        facility_cache = {facility.id: facility for facility in facilities}
        notifications = NotificationRepository(self.session)
        for condition in overdue_conditions:
            observed_condition_version = condition.row_version
            due_at = _as_utc(condition.due_at)
            overdue_days = max(1, int((scan_time - due_at).total_seconds() // 86400) + 1)
            level, escalation_role = _control_condition_escalation(overdue_days)
            facility = facility_cache.get(condition.facility_id) or self.session.scalars(
                select(CreditFacilityRecord).where(
                    CreditFacilityRecord.tenant_id == condition.tenant_id,
                    CreditFacilityRecord.id == condition.facility_id,
                )
            ).first()
            if not facility:
                continue
            if condition.escalation_level < level:
                condition.escalation_level = level
                condition.escalation_role = escalation_role
                condition.escalated_at = scan_time
                conditions_escalated += 1
                self.audit.append(
                    "facility_control_condition",
                    condition.id,
                    "facility_control_condition_escalated",
                    actor,
                    {
                        "tenant_id": condition.tenant_id,
                        "facility_id": condition.facility_id,
                        "overdue_days": overdue_days,
                        "escalation_level": level,
                        "escalation_role": escalation_role,
                    },
                )
                _, created = notifications.create_if_absent(
                    condition.tenant_id,
                    {
                        "case_id": facility.case_id,
                        "counterparty_id": facility.counterparty_id,
                        "recipient_role": escalation_role,
                        "category": "facility_control",
                        "level": "escalated" if level >= 2 else "overdue",
                        "severity": "critical" if level >= 2 else "warning",
                        "title": "审批控制条件升级督办" if level >= 2 else "审批控制条件已逾期",
                        "message": f"{facility.counterparty_name} 的控制条件“{condition.measure}”已逾期 {overdue_days} 天，请按当前升级责任及时督办。",
                        "action_json": {
                            "page": "facilities",
                            "case_id": facility.case_id,
                            "facility_id": facility.id,
                            "condition_id": condition.id,
                        },
                        "dedup_key": f"control-condition-sla:{condition.id}:L{level}:{escalation_role}",
                        "status": "unread",
                    }
                )
                condition_notifications_created += int(created)
            alert_opened, alert_changed = self._ensure_control_condition_alert(facility, condition, overdue_days, level, escalation_role)
            if alert_changed and condition.row_version == observed_condition_version:
                # Even when escalation/link fields are unchanged, a reopened
                # alert must validate the condition snapshot it was based on.
                # Escalation may already have flushed and guarded this version.
                condition.row_version += 1
            condition_alerts_opened += int(alert_opened)
        opened += condition_alerts_opened
        scan_result = {
            "tenant_id": tenant_id,
            "run_at": scan_time.isoformat(),
            "active_facilities_scanned": len(facilities),
            "facilities_expired": expired,
            "alerts_opened": opened,
            "control_conditions_scanned": len(overdue_conditions),
            "control_alerts_opened": condition_alerts_opened,
            "control_conditions_escalated": conditions_escalated,
            "control_notifications_created": condition_notifications_created,
        }
        self.audit.append("post_credit_scan", str(uuid4()), "post_credit_scan_completed", actor, scan_result)
        if commit:
            self.session.commit()
        else:
            self.session.flush()
        return scan_result

    def list_alerts(self, tenant_id: str, counterparty_id: str | None = None, facility_id: str | None = None) -> list[dict]:
        statement = select(FacilityAlertRecord, CreditFacilityRecord).join(CreditFacilityRecord, CreditFacilityRecord.id == FacilityAlertRecord.facility_id).where(
            FacilityAlertRecord.tenant_id == tenant_id,
            CreditFacilityRecord.tenant_id == tenant_id,
        ).order_by(FacilityAlertRecord.created_at.desc(), FacilityAlertRecord.id.desc())
        if counterparty_id:
            statement = statement.where(CreditFacilityRecord.counterparty_id == counterparty_id)
        if facility_id:
            statement = statement.where(FacilityAlertRecord.facility_id == facility_id)
        return [{**_alert_to_dict(alert), "counterparty_id": facility.counterparty_id, "counterparty_name": facility.counterparty_name} for alert, facility in self.session.execute(statement).all()]

    def risk_snapshot(self, tenant_id: str, facility_id: str) -> dict:
        """Return the current unresolved risk state used by renewal review gates."""
        unresolved_alerts = [item for item in self.list_alerts(tenant_id, facility_id=facility_id) if item["status"] != "resolved"]
        active_events = [item for item in self.list_risk_events(tenant_id, facility_id=facility_id) if item["status"] == "active"]
        # list_alerts already returns newest first; Python's stable sort only promotes
        # critical items and preserves recency within each severity group.
        unresolved_alerts.sort(key=lambda item: item["severity"] != "critical")
        return {
            "capture_status": "captured",
            "unresolved_alert_count": len(unresolved_alerts),
            "critical_alert_count": sum(item["severity"] == "critical" for item in unresolved_alerts),
            "active_risk_event_count": len(active_events),
            "critical_risk_event_count": sum(item["severity"] == "critical" for item in active_events),
            "signals": [
                {
                    "alert_type": item["alert_type"],
                    "severity": item["severity"],
                    "title": item["title"],
                    "message": item["message"],
                    "created_at": item["created_at"],
                }
                for item in unresolved_alerts[:5]
            ],
        }

    def acknowledge_alert(self, tenant_id: str, alert_id: str, actor: str) -> dict | None:
        alert = self.session.scalars(select(FacilityAlertRecord).where(
            FacilityAlertRecord.tenant_id == tenant_id,
            FacilityAlertRecord.id == alert_id,
        )).first()
        if not alert:
            return None
        if alert.status == "open":
            try:
                alert.status = "acknowledged"
                alert.acknowledged_at = datetime.now(timezone.utc)
                alert.acknowledged_by = actor
                self.audit.append("credit_facility", alert.facility_id, "facility_alert_acknowledged", actor, {"tenant_id": tenant_id, "alert_id": alert.id, "alert_type": alert.alert_type})
                self.session.commit()
            except (IntegrityError, StaleDataError) as exc:
                # Audit append may flush both the alert version and hash chain
                # before commit. Read the winner only after the entire attempt
                # rolls back; never overwrite a concurrent disposition.
                self.session.rollback()
                alert = self.session.scalars(select(FacilityAlertRecord).where(
                    FacilityAlertRecord.tenant_id == tenant_id,
                    FacilityAlertRecord.id == alert_id,
                )).first()
                if alert and alert.status not in {"acknowledged", "resolved"}:
                    raise ConcurrentUpdateError("预警确认发生并发冲突，请刷新预警后重试") from exc
            else:
                self.session.refresh(alert)
        return _alert_to_dict(alert) if alert else None

    def summary(self, tenant_id: str, counterparty_id: str | None = None) -> dict:
        facility_statement = select(CreditFacilityRecord).where(CreditFacilityRecord.tenant_id == tenant_id)
        if counterparty_id:
            facility_statement = facility_statement.where(CreditFacilityRecord.counterparty_id == counterparty_id)
        facilities = self.session.scalars(facility_statement).all()
        as_of = datetime.now(timezone.utc)
        # An unscanned expiry must not inflate spendable credit. Outstanding
        # balances remain an exposure regardless of the account's status.
        active = [item for item in facilities if item.status == "active" and _as_utc(item.expires_at) > as_of]
        frozen = [item for item in facilities if item.status == "frozen" and _as_utc(item.expires_at) > as_of]
        expired = [item for item in facilities if item.status != "closed" and (item.status == "expired" or _as_utc(item.expires_at) <= as_of)]
        closed = [item for item in facilities if item.status == "closed"]
        total_used = _money(sum((item.used_limit for item in facilities), Decimal("0.00")))
        active_used = _money(sum((item.used_limit for item in active), Decimal("0.00")))
        frozen_used = _money(sum((item.used_limit for item in frozen), Decimal("0.00")))
        expired_used = _money(sum((item.used_limit for item in expired), Decimal("0.00")))
        closed_used = _money(sum((item.used_limit for item in closed), Decimal("0.00")))
        facility_ids = [item.id for item in facilities]
        alert_statement = select(FacilityAlertRecord).where(
            FacilityAlertRecord.tenant_id == tenant_id,
            FacilityAlertRecord.status.in_(["open", "acknowledged"]),
        )
        if counterparty_id:
            alert_statement = alert_statement.where(FacilityAlertRecord.facility_id.in_(facility_ids))
        unresolved = self.session.scalars(alert_statement).all()
        control_scope = [
            FacilityControlConditionRecord.tenant_id == tenant_id,
            FacilityControlConditionRecord.status == "pending",
        ]
        if counterparty_id:
            control_scope.append(FacilityControlConditionRecord.facility_id.in_(facility_ids))
        return {
            "total_facilities": len(facilities),
            "as_of": as_of.isoformat(),
            "active_facilities": len(active),
            "approved_limit": float(_money(sum((item.approved_limit for item in active), Decimal("0.00")))),
            "used_limit": float(total_used),
            "active_used_limit": float(active_used),
            "restricted_used_limit": float(_money(total_used - active_used)),
            "frozen_used_limit": float(frozen_used),
            "expired_used_limit": float(expired_used),
            "closed_used_limit": float(closed_used),
            "other_used_limit": float(_money(total_used - active_used - frozen_used - expired_used - closed_used)),
            "available_limit": float(_money(sum((item.approved_limit - item.used_limit for item in active), Decimal("0.00")))),
            "high_utilization_facilities": sum(item.approved_limit > 0 and item.used_limit / item.approved_limit >= Decimal("0.90") for item in active),
            "unresolved_alerts": len(unresolved),
            "critical_alerts": sum(item.severity == "critical" for item in unresolved),
            "pending_control_conditions": self.session.scalar(
                select(func.count()).select_from(FacilityControlConditionRecord).where(
                    *control_scope,
                )
            ) if facility_ids or not counterparty_id else 0,
            "overdue_control_conditions": self.session.scalar(
                select(func.count()).select_from(FacilityControlConditionRecord).where(
                    *control_scope,
                    FacilityControlConditionRecord.due_at <= datetime.now(timezone.utc),
                )
            ) if facility_ids or not counterparty_id else 0,
            "critical_control_conditions": self.session.scalar(
                select(func.count()).select_from(FacilityControlConditionRecord).where(
                    *control_scope,
                    FacilityControlConditionRecord.escalation_level >= 2,
                )
            ) if facility_ids or not counterparty_id else 0,
        }

    def _ensure_control_condition_alert(
        self,
        facility: CreditFacilityRecord,
        condition: FacilityControlConditionRecord,
        overdue_days: int,
        level: int,
        escalation_role: str,
    ) -> tuple[bool, bool]:
        dedup_key = f"control-condition:{condition.id}"
        severity = "critical" if level >= 2 else "warning"
        role_labels = {"risk_manager": "风控经理", "approver": "授信审批人", "operations": "运营值班"}
        title = "审批控制条件严重逾期" if level >= 2 else "审批控制条件逾期"
        message = f"控制条件“{condition.measure}”已逾期 {overdue_days} 天，执行责任人为风控经理，当前升级督办角色：{role_labels[escalation_role]}。"
        alert = self.session.scalars(
            select(FacilityAlertRecord).where(
                FacilityAlertRecord.tenant_id == facility.tenant_id,
                FacilityAlertRecord.dedup_key == dedup_key,
            )
        ).first()
        opened = False
        if not alert:
            alert = FacilityAlertRecord(
                id=str(uuid4()),
                tenant_id=facility.tenant_id,
                facility_id=facility.id,
                alert_type="control_condition_overdue",
                severity=severity,
                title=title,
                message=message,
                dedup_key=dedup_key,
                status="open",
            )
            self.session.add(alert)
            opened = True
        else:
            alert.severity = severity
            alert.title = title
            alert.message = message
            if alert.status == "resolved":
                alert.status = "open"
                alert.acknowledged_at = None
                alert.acknowledged_by = None
                alert.disposition_action = None
                alert.disposition_note = None
                alert.resolved_at = None
                alert.resolved_by = None
                opened = True
        changed = opened or self.session.is_modified(alert, include_collections=False) or condition.linked_alert_id != alert.id
        condition.linked_alert_id = alert.id
        return opened, changed

    def _ensure_utilization_alert(self, facility: CreditFacilityRecord) -> bool:
        if facility.approved_limit <= 0 or facility.used_limit / facility.approved_limit < Decimal("0.90"):
            return False
        utilization = facility.used_limit / facility.approved_limit
        return self._ensure_alert(facility, "high_utilization", "critical", "额度使用率过高",
                                  f"额度使用率已达到 {utilization:.1%}。", f"utilization:{facility.id}:90")

    def _ensure_alert(self, facility: CreditFacilityRecord, alert_type: str, severity: str, title: str, message: str, dedup_key: str) -> bool:
        existing = self.session.scalars(select(FacilityAlertRecord).where(
            FacilityAlertRecord.tenant_id == facility.tenant_id,
            FacilityAlertRecord.dedup_key == dedup_key,
        )).first()
        if existing:
            if existing.status == "resolved":
                existing.status = "open"
                existing.acknowledged_at = None
                existing.acknowledged_by = None
                existing.disposition_action = None
                existing.disposition_note = None
                existing.resolved_at = None
                existing.resolved_by = None
                existing.message = message
                return True
            return False
        self.session.add(FacilityAlertRecord(id=str(uuid4()), tenant_id=facility.tenant_id, facility_id=facility.id, alert_type=alert_type, severity=severity, title=title, message=message, dedup_key=dedup_key, status="open"))
        return True

    def _resolve_alerts(self, tenant_id: str, facility_id: str, alert_type: str, actor: str, *, note: str = "触发条件已自动消除") -> list[str]:
        alerts = self.session.scalars(select(FacilityAlertRecord).where(FacilityAlertRecord.tenant_id == tenant_id, FacilityAlertRecord.facility_id == facility_id, FacilityAlertRecord.alert_type == alert_type, FacilityAlertRecord.status.in_(["open", "acknowledged"]))).all()
        now = datetime.now(timezone.utc)
        for alert in alerts:
            alert.status = "resolved"
            alert.disposition_action = "auto_resolved"
            alert.disposition_note = note
            alert.resolved_at = now
            alert.resolved_by = actor
        return [alert.id for alert in alerts]

    def _apply_control(self, facility: CreditFacilityRecord, action: str, target_limit: float | None, actor: str, reason: str) -> None:
        previous = {"status": facility.status, "approved_limit": float(_money(facility.approved_limit))}
        now = datetime.now(timezone.utc)
        if action == "freeze":
            if facility.status != "active":
                raise ValueError("只有生效中的授信可以冻结")
            facility.status = "frozen"
        elif action == "unfreeze":
            if facility.status != "frozen":
                raise ValueError("只有冻结中的授信可以解冻")
            if _as_utc(facility.expires_at) <= now:
                raise ValueError("授信已经到期，不能解冻")
            facility.status = "active"
        elif action == "reduce_limit":
            if facility.status not in {"active", "frozen"}:
                raise ValueError("当前授信状态不允许压降额度")
            if target_limit is None:
                raise ValueError("压降额度必须填写目标额度")
            target = credit_amount(target_limit, "管控目标额度", allow_zero=True)
            if target >= facility.approved_limit:
                raise ValueError("目标额度必须低于当前批准额度")
            if target < facility.used_limit:
                raise ValueError("目标额度不能低于当前已用额度，请先完成额度归还")
            facility.approved_limit = target
            self._ensure_utilization_alert(facility)
        elif action == "close":
            if facility.status not in {"active", "frozen", "expired"}:
                raise ValueError("当前授信状态不允许关闭")
            if facility.used_limit > 0:
                raise ValueError("仍有已用额度，不能关闭授信")
            facility.status = "closed"
        else:
            raise ValueError("不支持的授信控制动作")
        self.audit.append("credit_facility", facility.id, f"facility_{action}", actor, {"tenant_id": facility.tenant_id, "reason": reason, "previous": previous, "current": {"status": facility.status, "approved_limit": float(_money(facility.approved_limit))}})


def clear_persistent_data(session: Session) -> None:
    from backend.db_models import ScorecardDefinition
    session.execute(delete(TenantDecisionInputPolicyChangeRecord))
    session.execute(delete(SlaScanLeaseRecord))
    session.execute(delete(TenantUsageStatementRecord))
    session.execute(delete(TenantUsageDailyRecord))
    session.execute(delete(TenantEntitlementLifecycleRunRecord))
    session.execute(delete(TenantSupervisedUpgradeDecisionRecord))
    session.execute(delete(TenantSupervisedEvaluationRecord))
    session.execute(delete(TenantMonitoringRunRecord))
    session.execute(delete(TenantOutcomeLabelRecord))
    session.execute(delete(TenantOutcomeImportBatchRecord))
    session.execute(delete(TenantRolloutScanRecord))
    session.execute(delete(TenantRolloutEvaluationRecord))
    session.execute(delete(TenantRoutingDecisionRecord))
    session.execute(delete(TenantRolloutPolicyRecord))
    session.execute(delete(RuleCenterReplayComparisonException))
    session.execute(delete(RuleCenterReplayComparisonRun))
    session.execute(delete(TenantAssetOverrideRecord))
    session.execute(delete(TenantAssetBindingRecord))
    session.execute(delete(CounterpartyImportMappingTemplateRecord))
    session.execute(delete(CounterpartyImportBatchRecord))
    session.execute(delete(DecisionWebhookDeliveryRecord))
    session.execute(delete(DecisionJobItemRecord))
    session.execute(delete(DecisionJobRecord))
    session.execute(delete(AuditEventRecord))
    session.execute(delete(ModelGovernanceNotificationRecord))
    session.execute(delete(ModelMonitoringScheduleRecord))
    session.execute(delete(ModelMonitoringRunRecord))
    session.execute(delete(ModelMonitoringIssueRecord))
    session.execute(delete(ModelOutcomeImportRecord))
    session.execute(delete(ModelOutcomeRecord))
    session.execute(delete(NotificationRecord))
    session.execute(delete(RiskEventRecord))
    session.execute(delete(FacilityControlExtensionRecord))
    session.execute(delete(FacilityControlConditionRecord))
    session.execute(delete(FacilityAlertRecord))
    session.execute(delete(CreditUsageRecord))
    session.execute(delete(CreditFacilityRecord))
    session.execute(delete(EnterpriseIndicatorObservationRecord))
    session.execute(delete(DocumentCorrectionRecord))
    session.execute(delete(DocumentRecord))
    session.execute(delete(CreditReportRecord))
    session.execute(delete(DecisionVarianceRecord))
    session.execute(delete(EnterpriseDataResolutionRecord))
    session.execute(delete(EnterpriseDataFieldRecord))
    session.execute(delete(EnterpriseDataImportRecord))
    session.execute(delete(PortfolioRatingBatchRecord))
    session.execute(delete(RatingRunRecord))
    session.execute(delete(ModelSnapshotRecord))
    session.execute(delete(ModelReleaseRecord))
    # Break the nullable change -> validation-run -> definition -> change cycle
    # only within this explicit development/test reset transaction.
    session.execute(update(ModelChangeRecord).values(scorecard_validation_run_id=None))
    session.execute(delete(ScorecardDevelopmentRun))
    session.execute(delete(ScorecardValidationPolicy))
    # Published definitions retain a FK to their governed change; remove the
    # definitions after their validation runs, before deleting those changes.
    session.execute(delete(ScorecardDefinition))
    session.execute(delete(ModelChangeRecord))
    session.execute(delete(AuthorityPolicyActivationRunRecord))
    session.execute(delete(AuthorityPolicyEvidenceAnchorRecord))
    session.execute(delete(CreditAuthorityPolicyRecord))
    session.execute(delete(ApprovalCaseRecord))
    # Approval cases retain a RESTRICT reference to their decision evidence.
    session.execute(delete(DecisionExecutionRecord))
    session.commit()


def _case_to_dict(record: ApprovalCaseRecord) -> dict:
    sla_status, remaining_seconds = _approval_sla(record)
    return {
        "case_id": record.case_id,
        "tenant_id": record.tenant_id,
        "counterparty_id": record.counterparty_id,
        "counterparty_name": record.counterparty_name,
        "application_type": record.application_type or "new_credit",
        "source_facility_id": record.source_facility_id,
        "decision_execution_id": record.decision_execution_id,
        "current_stage": record.current_stage,
        "status": record.status,
        "completed_stages": deepcopy(record.completed_stages or []),
        "data": deepcopy(record.case_data or {}),
        "timeline": deepcopy(record.timeline or []),
        "row_version": record.row_version,
        "stage_started_at": utc_storage_timestamp(record.stage_started_at),
        "stage_due_at": utc_storage_timestamp(record.stage_due_at),
        "assigned_to": record.assigned_to,
        "assigned_to_name": record.assigned_to_name,
        "assigned_at": utc_storage_timestamp(record.assigned_at),
        "assignment_expires_at": utc_storage_timestamp(record.assignment_expires_at),
        "sla_status": sla_status,
        "remaining_seconds": remaining_seconds,
        "created_at": utc_storage_timestamp(record.created_at),
        "updated_at": utc_storage_timestamp(record.updated_at),
    }


def _approval_sla(record: ApprovalCaseRecord) -> tuple[str, int | None]:
    if record.status in {"已完成", "已拒绝", "已撤回"}:
        return "已停止", 0
    if record.status == "待补件":
        return "已暂停", 0
    if not record.stage_due_at:
        return "未设置", None
    due_at = record.stage_due_at if record.stage_due_at.tzinfo else record.stage_due_at.replace(tzinfo=timezone.utc)
    remaining = int((due_at - datetime.now(timezone.utc)).total_seconds())
    if remaining < 0:
        return "已超时", remaining
    warning_seconds = STAGE_SLA_HOURS.get(record.current_stage, 24) * 3600 * 0.25
    return ("即将超时" if remaining <= warning_seconds else "正常"), remaining


def _audit_to_dict(record: AuditEventRecord) -> dict:
    return {"id": record.id, "tenant_id": record.tenant_id, "scope_type": record.scope_type, "aggregate_type": record.aggregate_type, "aggregate_id": record.aggregate_id, "event_type": record.event_type, "actor": record.actor, "payload": deepcopy(record.payload), "previous_hash": record.previous_hash, "event_hash": record.event_hash, "created_at": record.created_at.isoformat() if record.created_at else None}


def _rating_run_to_dict(record: RatingRunRecord) -> dict:
    return {"id": record.id, "tenant_id": record.tenant_id, "counterparty_id": record.counterparty_id, "case_id": record.case_id, "template_key": record.template_key, "model_snapshot_id": record.model_snapshot_id, "input": deepcopy(record.input_json), "input_hash": record.input_hash, "result": deepcopy(record.result_json), "result_hash": record.result_hash, "asset_snapshot": deepcopy(record.asset_snapshot_json), "assets_hash": record.assets_hash, "created_at": record.created_at.isoformat() if record.created_at else None}


def _portfolio_rating_batch_to_dict(record: PortfolioRatingBatchRecord) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "batch_key": record.batch_key,
        "request_hash": record.request_hash,
        "template_key": record.template_key,
        "model_version": record.model_version,
        "model_snapshot_id": record.model_snapshot_id,
        "scope_type": record.scope_type,
        "status": record.status,
        "candidate_count": record.candidate_count,
        "success_count": record.success_count,
        "skipped_count": record.skipped_count,
        "summary": deepcopy(record.summary_json),
        "results": deepcopy(record.results_json),
        "skipped": deepcopy(record.skipped_json),
        "result_hash": record.result_hash,
        "asset_snapshot": deepcopy(record.asset_snapshot_json),
        "assets_hash": record.assets_hash,
        "created_by": record.created_by,
        "created_by_name": record.created_by_name,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _credit_report_to_dict(record: CreditReportRecord) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "report_no": record.report_no,
        "case_id": record.case_id,
        "counterparty_id": record.counterparty_id,
        "report_version": record.report_version,
        "report_type": record.report_type,
        "status": record.status,
        "snapshot": deepcopy(record.snapshot_json),
        "snapshot_hash": record.snapshot_hash,
        "object_key": record.object_key,
        "pdf_sha256": record.pdf_sha256,
        "object_version_id": record.object_version_id,
        "size_bytes": record.size_bytes,
        "created_by": record.created_by,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _decision_variance_to_dict(record: DecisionVarianceRecord) -> dict:
    variance = deepcopy(record.variance_json or {})
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "case_id": record.case_id,
        "counterparty_id": record.counterparty_id,
        "counterparty_name": record.counterparty_name,
        "rating_run_id": record.rating_run_id,
        "model_snapshot_id": record.model_snapshot_id,
        "direction": record.direction,
        "materiality": record.materiality,
        "recommendation": deepcopy(record.recommendation_json or {}),
        "final_decision": deepcopy(record.decision_json or {}),
        "changed_fields": variance.get("changed_fields", []),
        "deltas": variance.get("deltas", {}),
        "requires_reason": variance.get("requires_reason", False),
        "requires_compensating_controls": variance.get("requires_compensating_controls", False),
        "reason_category": record.reason_category,
        "reason_detail": record.reason_detail,
        "compensating_controls": deepcopy(record.compensating_controls or []),
        "decided_by": record.decided_by,
        "decided_at": record.decided_at.isoformat() if record.decided_at else None,
    }


def _enterprise_import_to_dict(record: EnterpriseDataImportRecord) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "import_key": record.import_key,
        "counterparty_id": record.counterparty_id,
        "source_type": record.source_type,
        "source_name": record.source_name,
        "source_priority": record.source_priority,
        "schema_version": record.schema_version,
        "as_of_date": record.as_of_date.isoformat() if record.as_of_date else None,
        "evidence_reference": record.evidence_reference,
        "payload_hash": record.payload_hash,
        "status": record.status,
        "field_count": record.field_count,
        "conflict_count": record.conflict_count,
        "stale_count": record.stale_count,
        "invalid_count": record.invalid_count,
        "quality_score": float(record.quality_score),
        "quality": deepcopy(record.quality_json or {}),
        "created_by": record.created_by,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _enterprise_field_to_dict(record: EnterpriseDataFieldRecord) -> dict:
    dynamic_freshness = freshness_status(record.field_path, record.observed_at)
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "import_id": record.import_id,
        "counterparty_id": record.counterparty_id,
        "field_path": record.field_path,
        "value": deepcopy(record.value_json),
        "value_hash": record.value_hash,
        "value_type": record.value_type,
        "source_type": record.source_type,
        "source_name": record.source_name,
        "source_priority": record.source_priority,
        "evidence_reference": record.evidence_reference,
        "evidence_locator": record.evidence_locator,
        "observed_at": record.observed_at.isoformat() if record.observed_at else None,
        "freshness_days": record.freshness_days,
        "freshness_status": dynamic_freshness,
        "validation_status": record.validation_status,
        "conflict_status": record.conflict_status,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _enterprise_resolution_to_dict(record: EnterpriseDataResolutionRecord) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "counterparty_id": record.counterparty_id,
        "field_path": record.field_path,
        "selected_field_id": record.selected_field_id,
        "selected_value": deepcopy(record.selected_value_json),
        "selected_value_hash": record.selected_value_hash,
        "candidate_snapshot_hash": record.candidate_snapshot_hash,
        "candidate_count": record.candidate_count,
        "reason_category": record.reason_category,
        "rationale": record.rationale,
        "status": record.status,
        "created_by": record.created_by,
        "created_by_name": record.created_by_name,
        "reviewed_by": record.reviewed_by,
        "reviewed_by_name": record.reviewed_by_name,
        "reviewed_at": record.reviewed_at.isoformat() if record.reviewed_at else None,
        "review_comment": record.review_comment,
        "row_version": record.row_version,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


def _candidate_snapshot_hash(candidates: list[dict]) -> str:
    return content_hash(sorted(
        (item["id"], item["value_hash"], item["source_type"], item["observed_at"])
        for item in candidates
    ))


def _indicator_observation_to_dict(record: EnterpriseIndicatorObservationRecord) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "counterparty_id": record.counterparty_id,
        "indicator_id": record.indicator_id,
        "indicator_name": record.indicator_name,
        "values": deepcopy(record.values_json),
        "values_hash": record.values_hash,
        "definition_snapshot": deepcopy(record.definition_snapshot_json),
        "definition_snapshot_hash": record.definition_snapshot_hash,
        "evidence_document_id": record.evidence_document_id,
        "evidence_reference": record.evidence_reference,
        "observed_at": record.observed_at.isoformat() if record.observed_at else None,
        "status": record.status,
        "created_by": record.created_by,
        "created_by_name": record.created_by_name,
        "reviewed_by": record.reviewed_by,
        "reviewed_by_name": record.reviewed_by_name,
        "reviewed_at": record.reviewed_at.isoformat() if record.reviewed_at else None,
        "review_comment": record.review_comment,
        "row_version": record.row_version,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


def _document_to_dict(record: DocumentRecord) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "counterparty_id": record.counterparty_id,
        "case_id": record.case_id,
        "document_type": record.document_type,
        "original_name": record.original_name,
        "object_key": record.object_key,
        "object_version_id": record.object_version_id,
        "content_type": record.content_type,
        "size_bytes": record.size_bytes,
        "sha256": record.sha256,
        "uploaded_by": record.uploaded_by,
        "status": record.status,
        "checklist": deepcopy(record.checklist_json or []),
        "review_status": record.review_status,
        "review_comment": record.review_comment,
        "reviewed_by": record.reviewed_by,
        "reviewed_by_name": record.reviewed_by_name,
        "reviewed_at": utc_storage_timestamp(record.reviewed_at),
        "source_document_id": record.source_document_id,
        "carried_over_by": record.carried_over_by,
        "carried_over_at": utc_storage_timestamp(record.carried_over_at),
        "row_version": record.row_version,
        "created_at": utc_storage_timestamp(record.created_at),
    }


def _document_correction_to_dict(record: DocumentCorrectionRecord) -> dict:
    sla = correction_sla_snapshot(record.status, record.sla_due_at)
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "counterparty_id": record.counterparty_id,
        "case_id": record.case_id,
        "document_type": record.document_type,
        "original_document_id": record.original_document_id,
        "current_document_id": record.current_document_id,
        "version_document_ids": deepcopy(record.version_document_ids_json or []),
        "status": record.status,
        "reason": record.reason,
        "failed_check_keys": deepcopy(record.failed_check_keys_json or []),
        "attempt_count": record.attempt_count,
        "requested_by": record.requested_by,
        "requested_by_name": record.requested_by_name,
        "requested_at": utc_storage_timestamp(record.requested_at),
        "assigned_role": record.assigned_role,
        "assigned_to": record.assigned_to,
        "assigned_to_name": record.assigned_to_name,
        "assigned_at": utc_storage_timestamp(record.assigned_at),
        "assignment_expires_at": utc_storage_timestamp(record.assignment_expires_at),
        "sla_started_at": utc_storage_timestamp(record.sla_started_at),
        "sla_due_at": utc_storage_timestamp(record.sla_due_at),
        "reminder_count": record.reminder_count,
        "last_reminded_at": utc_storage_timestamp(record.last_reminded_at),
        "extension_count": record.extension_count,
        "total_extension_hours": record.total_extension_hours,
        **sla,
        "resolved_by": record.resolved_by,
        "resolved_by_name": record.resolved_by_name,
        "resolved_at": utc_storage_timestamp(record.resolved_at),
        "row_version": record.row_version,
        "created_at": utc_storage_timestamp(record.created_at),
        "updated_at": utc_storage_timestamp(record.updated_at),
    }


def _notification_to_dict(record: NotificationRecord) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "case_id": record.case_id,
        "counterparty_id": record.counterparty_id,
        "recipient_role": record.recipient_role,
        "recipient_subject": record.recipient_subject,
        "category": record.category,
        "level": record.level,
        "severity": record.severity,
        "title": record.title,
        "message": record.message,
        "action": deepcopy(record.action_json or {}),
        "status": record.status,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "read_at": record.read_at.isoformat() if record.read_at else None,
    }


def _facility_to_dict(record: CreditFacilityRecord) -> dict:
    approved = _money(record.approved_limit)
    used = _money(record.used_limit)
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "case_id": record.case_id,
        "counterparty_id": record.counterparty_id,
        "counterparty_name": record.counterparty_name,
        "approved_limit": float(approved),
        "used_limit": float(used),
        "opening_balance": float(_money(record.opening_balance)),
        "supersedes_facility_id": record.supersedes_facility_id,
        "available_limit": float(_money(approved - used)),
        "utilization_rate": float(round(used / approved, 4)) if approved else 0,
        "payment_term_days": record.payment_term_days,
        "rating": record.rating,
        "access_strategy": record.access_strategy,
        "monitoring_frequency": record.monitoring_frequency,
        "status": record.status,
        "effective_at": record.effective_at.isoformat() if record.effective_at else None,
        "expires_at": record.expires_at.isoformat() if record.expires_at else None,
        "last_review_at": record.last_review_at.isoformat() if record.last_review_at else None,
        "next_review_at": record.next_review_at.isoformat() if record.next_review_at else None,
        "row_version": record.row_version,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


def _facility_control_condition_to_dict(
    record: FacilityControlConditionRecord,
    extensions: list[FacilityControlExtensionRecord] | None = None,
) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "facility_id": record.facility_id,
        "source_case_id": record.source_case_id,
        "source_review_hash": record.source_review_hash,
        "sequence": record.sequence,
        "measure": record.measure,
        "owner_role": record.owner_role,
        "status": record.status,
        "due_at": record.due_at.isoformat() if record.due_at else None,
        "escalation_level": record.escalation_level,
        "escalation_role": record.escalation_role,
        "escalated_at": record.escalated_at.isoformat() if record.escalated_at else None,
        "linked_alert_id": record.linked_alert_id,
        "extension_requests": [_facility_control_extension_to_dict(item) for item in (extensions or [])],
        **_control_condition_sla(record),
        "completion_note": record.completion_note,
        "completed_by": record.completed_by,
        "completed_at": record.completed_at.isoformat() if record.completed_at else None,
        "row_version": record.row_version,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _facility_control_extension_to_dict(record: FacilityControlExtensionRecord) -> dict:
    return {
        "id": record.id,
        "tenant_id": record.tenant_id,
        "condition_id": record.condition_id,
        "facility_id": record.facility_id,
        "extension_days": record.extension_days,
        "previous_due_at": record.previous_due_at.isoformat() if record.previous_due_at else None,
        "proposed_due_at": record.proposed_due_at.isoformat() if record.proposed_due_at else None,
        "reason": record.reason,
        "status": record.status,
        "requested_by": record.requested_by,
        "requested_by_name": record.requested_by_name,
        "requested_at": record.requested_at.isoformat() if record.requested_at else None,
        "reviewed_by": record.reviewed_by,
        "reviewed_by_name": record.reviewed_by_name,
        "reviewed_at": record.reviewed_at.isoformat() if record.reviewed_at else None,
        "review_comment": record.review_comment,
        "row_version": record.row_version,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _control_condition_escalation(overdue_days: int) -> tuple[int, str]:
    if overdue_days >= 30:
        return 3, "operations"
    if overdue_days >= 7:
        return 2, "approver"
    return 1, "risk_manager"


def _control_condition_sla(record: FacilityControlConditionRecord, now: datetime | None = None) -> dict:
    if record.status == "completed":
        return {"sla_status": "completed", "days_remaining": None, "overdue_days": 0}
    current = _as_utc(now or datetime.now(timezone.utc))
    due_at = _as_utc(record.due_at)
    seconds_remaining = (due_at - current).total_seconds()
    if seconds_remaining < 0:
        overdue_days = max(1, int((-seconds_remaining) // 86400) + 1)
        return {"sla_status": "overdue", "days_remaining": 0, "overdue_days": overdue_days}
    days_remaining = int(seconds_remaining // 86400) + (1 if seconds_remaining % 86400 else 0)
    return {
        "sla_status": "due_soon" if days_remaining <= 3 else "on_track",
        "days_remaining": days_remaining,
        "overdue_days": 0,
    }


def _usage_to_dict(record: CreditUsageRecord) -> dict:
    return {"id": record.id, "tenant_id": record.tenant_id, "facility_id": record.facility_id, "transaction_ref": record.transaction_ref, "transaction_type": record.transaction_type, "amount": float(_money(record.amount)), "balance_after": float(_money(record.balance_after)), "occurred_at": record.occurred_at.isoformat(), "actor": record.actor, "reason": record.reason, "created_at": record.created_at.isoformat() if record.created_at else None}


def _alert_to_dict(record: FacilityAlertRecord) -> dict:
    return {"id": record.id, "tenant_id": record.tenant_id, "facility_id": record.facility_id, "alert_type": record.alert_type, "severity": record.severity, "title": record.title, "message": record.message, "status": record.status, "created_at": record.created_at.isoformat() if record.created_at else None, "acknowledged_at": record.acknowledged_at.isoformat() if record.acknowledged_at else None, "acknowledged_by": record.acknowledged_by, "disposition_action": record.disposition_action, "disposition_note": record.disposition_note, "resolved_at": record.resolved_at.isoformat() if record.resolved_at else None, "resolved_by": record.resolved_by, "row_version": record.row_version}


def _risk_event_to_dict(record: RiskEventRecord) -> dict:
    return {"id": record.id, "tenant_id": record.tenant_id, "facility_id": record.facility_id, "external_event_id": record.external_event_id, "event_type": record.event_type, "source": record.source, "severity": record.severity, "occurred_at": record.occurred_at.isoformat(), "title": record.title, "description": record.description, "payload": deepcopy(record.event_payload or {}), "linked_alert_id": record.linked_alert_id, "status": record.status, "resolved_at": record.resolved_at.isoformat() if record.resolved_at else None, "created_by": record.created_by, "created_at": record.created_at.isoformat() if record.created_at else None}


def _risk_event_matches(record: RiskEventRecord, facility_id: str, payload: dict) -> bool:
    return (
        record.facility_id == facility_id
        and record.event_type == payload["event_type"]
        and record.source == payload["source"]
        and record.severity == payload["severity"]
        and _as_utc(record.occurred_at) == _as_utc(payload["occurred_at"])
        and record.title == payload["title"]
        and record.description == payload["description"]
        and (record.event_payload or {}) == payload.get("payload", {})
    )


def _as_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _money(value: object) -> Decimal:
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError("金额必须是有限数字")
        return number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("金额必须是有效数字") from exc


def _model_change_to_dict(record: ModelChangeRecord) -> dict:
    scorecard_validation_evidence = deepcopy(record.scorecard_validation_evidence_json or {})
    if scorecard_validation_evidence:
        scorecard_validation_evidence["binding_hash"] = record.scorecard_validation_binding_hash
    calibration_evidence = deepcopy(record.calibration_evidence_json or {})
    if calibration_evidence:
        calibration_evidence["binding_hash"] = record.calibration_evidence_binding_hash
    supervised_validation_evidence = deepcopy(record.supervised_validation_evidence_json or {})
    if supervised_validation_evidence:
        supervised_validation_evidence["binding_hash"] = record.supervised_validation_binding_hash
    return {
        "id": record.id,
        "template_key": record.template_key,
        "base_version": record.base_version,
        "candidate_version": record.candidate_version,
        "status": record.status,
        "config": deepcopy(record.config_json),
        "validation": deepcopy(record.validation_json),
        "impact": deepcopy(record.impact_json),
        "comparison_evidence": deepcopy(record.comparison_evidence_json or {}),
        "scorecard_validation_evidence": scorecard_validation_evidence,
        "calibration_evidence": calibration_evidence,
        "supervised_validation_evidence": supervised_validation_evidence,
        "change_reason": record.change_reason,
        "created_by": record.created_by,
        "created_by_name": record.created_by_name,
        "submitted_at": record.submitted_at.isoformat() if record.submitted_at else None,
        "reviewed_by": record.reviewed_by,
        "reviewed_by_name": record.reviewed_by_name,
        "reviewed_at": record.reviewed_at.isoformat() if record.reviewed_at else None,
        "review_comment": record.review_comment,
        "published_at": record.published_at.isoformat() if record.published_at else None,
        "effective_at": record.effective_at.isoformat() if record.effective_at else None,
        "row_version": record.row_version,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


def _model_release_to_dict(record: ModelReleaseRecord) -> dict:
    return {
        "id": record.id,
        "template_key": record.template_key,
        "model_version": record.model_version,
        "config_hash": record.config_hash,
        "source_change_id": record.source_change_id,
        "is_active": record.is_active,
        "published_by": record.published_by,
        "published_at": record.published_at.isoformat() if record.published_at else None,
    }


def _model_outcome_to_dict(record: ModelOutcomeRecord) -> dict:
    return {
        "id": record.id,
        "external_observation_id": record.external_observation_id,
        "source": record.source,
        "template_key": record.template_key,
        "model_version": record.model_version,
        "counterparty_id": record.counterparty_id,
        "population_period": record.population_period,
        "predicted_score": float(record.predicted_score),
        "predicted_pd": float(record.predicted_pd),
        "observed_event": record.observed_event,
        "prediction_at": record.prediction_at.isoformat(),
        "observation_end": record.observation_end.isoformat(),
        "evidence_reference": record.evidence_reference,
        "verification_status": record.verification_status,
        "verified_by": record.verified_by,
        "verified_at": record.verified_at.isoformat() if record.verified_at else None,
        "verification_note": record.verification_note,
        "row_version": record.row_version,
        "created_by": record.created_by,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _outcome_import_to_dict(record: ModelOutcomeImportRecord) -> dict:
    return {
        "id": record.id,
        "import_key": record.import_key,
        "source": record.source,
        "template_key": record.template_key,
        "population_period": record.population_period,
        "payload_hash": record.payload_hash,
        "status": record.status,
        "expected_count": record.expected_count,
        "received_count": record.received_count,
        "count_variance": record.received_count - record.expected_count,
        "created_count": record.created_count,
        "idempotent_count": record.idempotent_count,
        "rejected_count": record.rejected_count,
        "results": deepcopy(record.results_json or []),
        "error_message": record.error_message,
        "created_by": record.created_by,
        "started_at": record.started_at.isoformat() if record.started_at else None,
        "completed_at": record.completed_at.isoformat() if record.completed_at else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _model_outcome_matches(record: ModelOutcomeRecord, payload: dict) -> bool:
    return (
        record.template_key == payload["template_key"]
        and record.model_version == payload["model_version"]
        and record.counterparty_id == payload["counterparty_id"]
        and record.population_period == payload["population_period"]
        and float(record.predicted_score) == float(payload["predicted_score"])
        and float(record.predicted_pd) == float(payload["predicted_pd"])
        and record.observed_event == payload["observed_event"]
        and _as_utc(record.prediction_at) == _as_utc(payload["prediction_at"])
        and _as_utc(record.observation_end) == _as_utc(payload["observation_end"])
        and record.evidence_reference == payload["evidence_reference"]
    )


def _monitoring_issue_to_dict(record: ModelMonitoringIssueRecord) -> dict:
    return {
        "id": record.id,
        "template_key": record.template_key,
        "model_version": record.model_version,
        "dataset_id": record.dataset_id,
        "evidence_level": record.evidence_level,
        "metric_key": record.metric_key,
        "metric_label": record.metric_label,
        "metric_value": float(record.metric_value) if record.metric_value is not None else None,
        "metric_status": record.metric_status,
        "severity": record.severity,
        "title": record.title,
        "description": record.description,
        "status": record.status,
        "owner": record.owner,
        "remediation_plan": record.remediation_plan,
        "remediation_result": record.remediation_result,
        "remediated_by": record.remediated_by,
        "revalidation_conclusion": record.revalidation_conclusion,
        "revalidated_by": record.revalidated_by,
        "linked_change_id": record.linked_change_id,
        "due_at": record.due_at.isoformat() if record.due_at else None,
        "closed_at": record.closed_at.isoformat() if record.closed_at else None,
        "row_version": record.row_version,
        "created_by": record.created_by,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


def _monitoring_run_to_dict(record: ModelMonitoringRunRecord) -> dict:
    return {
        "id": record.id,
        "run_key": record.run_key,
        "template_key": record.template_key,
        "model_version": record.model_version,
        "as_of_period": record.as_of_period,
        "trigger_type": record.trigger_type,
        "status": record.status,
        "effective_source": record.effective_source,
        "evidence_level": record.evidence_level,
        "dataset_id": record.dataset_id,
        "readiness": deepcopy(record.readiness_json or {}),
        "monitoring": deepcopy(record.monitoring_json or {}),
        "evidence_hash": monitoring_run_evidence_hash(record),
        "issue_ids": deepcopy(record.issue_ids or []),
        "error_message": record.error_message,
        "actor": record.actor,
        "started_at": record.started_at.isoformat() if record.started_at else None,
        "completed_at": record.completed_at.isoformat() if record.completed_at else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def monitoring_run_evidence_hash(record: ModelMonitoringRunRecord) -> str:
    """Hash the immutable monitoring result fields used by model-risk reacceptance binding."""
    return content_hash({
        "id": record.id, "run_key": record.run_key, "template_key": record.template_key,
        "model_version": record.model_version, "as_of_period": record.as_of_period,
        "status": record.status, "effective_source": record.effective_source,
        "evidence_level": record.evidence_level, "dataset_id": record.dataset_id,
        "readiness": record.readiness_json or {}, "monitoring": record.monitoring_json or {},
        "issue_ids": record.issue_ids or [], "completed_at": record.completed_at.isoformat() if record.completed_at else None,
    })


def _monitoring_schedule_to_dict(record: ModelMonitoringScheduleRecord) -> dict:
    return {
        "id": record.id,
        "template_key": record.template_key,
        "cadence": record.cadence,
        "timezone_name": record.timezone_name,
        "enabled": record.enabled,
        "next_run_at": record.next_run_at.isoformat(),
        "last_scheduled_for": record.last_scheduled_for.isoformat() if record.last_scheduled_for else None,
        "last_run_at": record.last_run_at.isoformat() if record.last_run_at else None,
        "last_run_id": record.last_run_id,
        "last_status": record.last_status,
        "last_error": record.last_error,
        "row_version": record.row_version,
        "created_by": record.created_by,
        "updated_by": record.updated_by,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }


def _advance_schedule_at(value: datetime, cadence: str) -> datetime:
    months = 1 if cadence == "monthly" else 3
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    month_days = (31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    return value.replace(year=year, month=month, day=min(value.day, month_days[month - 1]))


def _governance_notification_to_dict(record: ModelGovernanceNotificationRecord) -> dict:
    return {
        "id": record.id,
        "monitoring_run_id": record.monitoring_run_id,
        "monitoring_issue_id": record.monitoring_issue_id,
        "template_key": record.template_key,
        "recipient_role": record.recipient_role,
        "severity": record.severity,
        "title": record.title,
        "message": record.message,
        "status": record.status,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "read_at": record.read_at.isoformat() if record.read_at else None,
        "read_by": record.read_by,
    }


def _order_hash_chain(events: list[dict]) -> list[dict]:
    if len(events) < 2:
        return events
    by_previous = {event["previous_hash"]: event for event in events}
    ordered = []
    current_hash = ""
    while current_hash in by_previous:
        event = by_previous[current_hash]
        ordered.append(event)
        current_hash = event["event_hash"]
    return ordered if len(ordered) == len(events) else events


class IndicatorDefinitionRepository:
    """Publish versioned indicator definitions with governance evidence."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def publish_indicator(
        self,
        definition: dict,
        actor: str,
        actor_name: str,
    ) -> IndicatorDefinition:
        from rating.indicator_definition_validation import validate_screening_indicator

        validation = validate_screening_indicator(definition)
        if not validation["valid"]:
            raise ValueError("指标配置无效：" + "；".join(validation["errors"]))
        code = str(definition.get("code") or "").strip()
        if not code:
            raise ValueError("指标编码不能为空")

        latest = self.session.scalars(
            select(IndicatorDefinition)
            .where(IndicatorDefinition.code == code)
            .order_by(IndicatorDefinition.version.desc())
        ).first()
        new_version = latest.version + 1 if latest else 1
        now = datetime.now(timezone.utc)
        config_hash = content_hash(definition)

        active_records = self.session.scalars(
            select(IndicatorDefinition).where(
                IndicatorDefinition.code == code,
                IndicatorDefinition.is_active.is_(True),
            )
        ).all()
        for active in active_records:
            active.is_active = False
            active.updated_at = now

        indicator = IndicatorDefinition(
            id=str(uuid4()),
            code=code,
            name=definition["name"],
            category=definition["category"],
            layer=definition["layer"],
            data_type=definition["data_type"],
            field_path=definition.get("field_path"),
            expression=definition.get("expression"),
            dependencies=deepcopy(definition.get("dependencies")),
            scoring_json=deepcopy(definition["scoring_json"]),
            max_score=definition.get("max_score", 3.0),
            default_weight=definition.get("default_weight", 1.0),
            source_references=deepcopy(definition.get("source_references")),
            seed_source=definition.get("seed_source"),
            version=new_version,
            status="published",
            is_active=True,
            row_version=1,
            created_at=now,
            created_by=actor,
        )
        change = ModelChangeRecord(
            id=str(uuid4()),
            template_key=code,
            base_version=str(latest.version) if latest else "0",
            candidate_version=str(new_version),
            status="published",
            entity_type="indicator",
            config_json=deepcopy(definition),
            validation_json={**validation, "config_hash": config_hash},
            impact_json={},
            change_reason=f"publish indicator {code} v{new_version}",
            created_by=actor,
            created_by_name=actor_name,
            submitted_at=now,
            published_at=now,
        )

        try:
            if active_records:
                self.session.flush()
            self.session.add_all([indicator, change])
            self.session.flush()
            self.audit.append(
                "indicator_definition",
                indicator.id,
                "indicator_published",
                actor_name,
                {
                    "code": code,
                    "version": new_version,
                    "change_id": change.id,
                    "config_hash": config_hash,
                },
            )
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError(
                "指标定义发布发生并发冲突，请刷新后重试"
            ) from exc

        self.session.refresh(indicator)
        return indicator


class _VersionedRuleCenterRepository:
    model = None
    entity_type = ""
    aggregate_type = ""
    event_type = ""
    entity_label = "定义"

    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def _publish(
        self,
        definition: dict,
        actor: str,
        actor_name: str,
        governance_change: ModelChangeRecord | None = None,
        commit: bool = True,
    ):
        code = str(definition.get("code") or "").strip()
        if not code:
            raise ValueError(f"{self.entity_label}编码不能为空")

        self._validate(definition)
        latest = self.session.scalars(
            select(self.model)
            .where(self.model.code == code)
            .order_by(self.model.version.desc())
        ).first()
        if governance_change is not None:
            try:
                new_version = int(governance_change.candidate_version)
            except (TypeError, ValueError) as exc:
                raise ValueError("治理候选版本必须是正整数") from exc
            if new_version <= (latest.version if latest else 0):
                raise ConcurrentUpdateError(
                    f"{self.entity_label}生效版本已变化，请基于最新版本重新创建草稿"
                )
        else:
            candidate_versions = self.session.scalars(
                select(ModelChangeRecord.candidate_version).where(
                    ModelChangeRecord.entity_type == self.entity_type,
                    ModelChangeRecord.template_key == code,
                )
            ).all()
            numeric_versions = [
                int(value) for value in candidate_versions if str(value).isdigit()
            ]
            new_version = max(
                [latest.version if latest else 0, *numeric_versions]
            ) + 1
        now = datetime.now(timezone.utc)
        config_hash = content_hash(definition)
        active_records = self.session.scalars(
            select(self.model).where(
                self.model.code == code,
                self.model.is_active.is_(True),
            )
        ).all()
        for active in active_records:
            active.is_active = False
            active.updated_at = now

        published = self._build_definition(
            definition, code, new_version, now, actor
        )
        change = governance_change or ModelChangeRecord(
            id=str(uuid4()),
            template_key=code,
            base_version=str(latest.version) if latest else "0",
            candidate_version=str(new_version),
            status="published",
            entity_type=self.entity_type,
            config_json=deepcopy(definition),
            validation_json={"valid": True, "config_hash": config_hash},
            impact_json={},
            change_reason=f"publish {self.entity_type} {code} v{new_version}",
            created_by=actor,
            created_by_name=actor_name,
            submitted_at=now,
            published_at=now,
        )
        if governance_change is not None:
            change.status = "published"
            change.published_at = now
            change.effective_at = change.effective_at or now
        try:
            if active_records:
                self.session.flush()
            self.session.add_all([published, change])
            self.session.flush()
            self.audit.append(
                self.aggregate_type,
                published.id,
                self.event_type,
                actor_name,
                {
                    "code": code,
                    "version": new_version,
                    "change_id": change.id,
                    "config_hash": config_hash,
                },
            )
            if governance_change is not None:
                self.audit.append(
                    "rule_center_change",
                    change.id,
                    f"{self.entity_type}_change_activated",
                    actor_name,
                    {
                        "code": code,
                        "version": new_version,
                        "definition_id": published.id,
                        "config_hash": config_hash,
                    },
                )
            if commit:
                self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError(
                f"{self.entity_label}发布发生并发冲突，请刷新后重试"
            ) from exc

        if commit:
            self.session.refresh(published)
        return published

    def _validate(self, definition: dict) -> None:
        return None

    def _build_definition(
        self,
        definition: dict,
        code: str,
        version: int,
        now: datetime,
        actor: str,
    ):
        raise NotImplementedError


class RuleDefinitionRepository(_VersionedRuleCenterRepository):
    """Publish versioned rule definitions with governance evidence."""

    model = RuleDefinition
    entity_type = "rule"
    aggregate_type = "rule_definition"
    event_type = "rule_published"
    entity_label = "规则"

    def publish_rule(
        self, definition: dict, actor: str, actor_name: str
    ) -> RuleDefinition:
        return self._publish(definition, actor, actor_name)

    def publish_governed_rule(
        self,
        definition: dict,
        change: ModelChangeRecord,
        actor: str,
        actor_name: str,
    ) -> RuleDefinition:
        return self._publish(definition, actor, actor_name, change)

    def _build_definition(self, definition, code, version, now, actor):
        return RuleDefinition(
            id=str(uuid4()),
            code=code,
            name=definition["name"],
            rule_type=definition.get("rule_type", "strong_rule"),
            category=definition.get("category"),
            enabled=definition.get("enabled", True),
            conditions_json=deepcopy(definition.get("conditions_json", [])),
            condition_relation=definition.get("condition_relation", "all"),
            actions_json=deepcopy(definition.get("actions_json", [])),
            priority=definition.get("priority", 999),
            version=version,
            status="published",
            is_active=True,
            row_version=1,
            created_at=now,
            created_by=actor,
        )


class RuleSetDefinitionRepository(_VersionedRuleCenterRepository):
    """Publish rule sets only when every referenced rule is deployable."""

    model = RuleSetDefinition
    entity_type = "rule_set"
    aggregate_type = "rule_set_definition"
    event_type = "rule_set_published"
    entity_label = "规则集"

    def publish_rule_set(
        self, definition: dict, actor: str, actor_name: str
    ) -> RuleSetDefinition:
        return self._publish(definition, actor, actor_name)

    def publish_governed_rule_set(
        self,
        definition: dict,
        change: ModelChangeRecord,
        actor: str,
        actor_name: str,
    ) -> RuleSetDefinition:
        return self._publish(definition, actor, actor_name, change)

    def _validate(self, definition: dict) -> None:
        rule_codes = definition.get("rule_codes")
        if not isinstance(rule_codes, list) or not rule_codes:
            raise ValueError("规则集至少需要引用一条规则")
        normalized = [str(code).strip() for code in rule_codes]
        if any(not code for code in normalized):
            raise ValueError("规则集不能包含空规则引用")
        if len(normalized) != len(set(normalized)):
            raise ValueError("规则集不能重复引用同一规则")
        available = set(
            self.session.scalars(
                select(RuleDefinition.code).where(
                    RuleDefinition.code.in_(normalized),
                    RuleDefinition.status == "published",
                    RuleDefinition.is_active.is_(True),
                )
            ).all()
        )
        missing = [code for code in normalized if code not in available]
        if missing:
            raise ValueError(f"规则集引用了未发布或未激活的规则: {', '.join(missing)}")

    def _build_definition(self, definition, code, version, now, actor):
        return RuleSetDefinition(
            id=str(uuid4()),
            code=code,
            name=definition["name"],
            rule_codes=[str(item).strip() for item in definition["rule_codes"]],
            evaluation_strategy=definition.get(
                "evaluation_strategy", "most_restrictive"
            ),
            version=version,
            status="published",
            is_active=True,
            row_version=1,
            created_at=now,
            created_by=actor,
        )


class DecisionPipelineRepository(_VersionedRuleCenterRepository):
    """Publish validated decision pipelines with resolved rule-set dependencies."""

    model = DecisionPipelineDefinition
    entity_type = "pipeline"
    aggregate_type = "pipeline_definition"
    event_type = "pipeline_published"
    entity_label = "决策管线"
    supported_stage_types = {
        "scoring",
        "strong_rules",
        "risk_screening",
        "strategy_mapping",
        "admission",
    }

    def publish_pipeline(
        self, definition: dict, actor: str, actor_name: str
    ) -> DecisionPipelineDefinition:
        return self._publish(definition, actor, actor_name)

    def publish_governed_pipeline(
        self,
        definition: dict,
        change: ModelChangeRecord,
        actor: str,
        actor_name: str,
    ) -> DecisionPipelineDefinition:
        return self._publish(definition, actor, actor_name, change)

    def _validate(self, definition: dict) -> None:
        stages = definition.get("stages_json")
        if not isinstance(stages, list) or not stages:
            raise ValueError("决策管线至少需要一个阶段")
        if not isinstance(stages[0], dict) or stages[0].get("stage_type") != "scoring":
            raise ValueError("决策管线必须以 scoring 阶段开始")

        references = []
        for stage in stages:
            if not isinstance(stage, dict):
                raise ValueError("决策管线阶段必须是对象")
            stage_type = str(stage.get("stage_type") or "").strip()
            if stage_type not in self.supported_stage_types:
                raise ValueError(f"不支持的决策管线阶段: {stage_type or '<empty>'}")
            if "rule_set_code" in stage:
                rule_set_code = str(stage.get("rule_set_code") or "").strip()
                if not rule_set_code:
                    raise ValueError("决策管线不能包含空规则集引用")
                references.append(rule_set_code)

        if len(references) != len(set(references)):
            raise ValueError("决策管线不能重复引用同一规则集")
        if references:
            available = set(
                self.session.scalars(
                    select(RuleSetDefinition.code).where(
                        RuleSetDefinition.code.in_(references),
                        RuleSetDefinition.status == "published",
                        RuleSetDefinition.is_active.is_(True),
                    )
                ).all()
            )
            missing = [code for code in references if code not in available]
            if missing:
                raise ValueError(
                    "决策管线引用了未发布或未激活的规则集: "
                    + ", ".join(missing)
                )

    def _build_definition(self, definition, code, version, now, actor):
        return DecisionPipelineDefinition(
            id=str(uuid4()),
            code=code,
            name=definition["name"],
            stages_json=deepcopy(definition["stages_json"]),
            version=version,
            status="published",
            is_active=True,
            row_version=1,
            created_at=now,
            created_by=actor,
        )


class RuleCenterGovernanceRepository:
    """Manage maker-checker candidates without exposing drafts to runtime loaders."""

    _models = {
        "rule": RuleDefinition,
        "rule_set": RuleSetDefinition,
        "pipeline": DecisionPipelineDefinition,
    }

    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def list_changes(
        self, asset_type: str | None = None, code: str | None = None
    ) -> list[dict]:
        statement = select(ModelChangeRecord).where(
            ModelChangeRecord.entity_type.in_(tuple(self._models))
        )
        if asset_type:
            self._ensure_asset_type(asset_type)
            statement = statement.where(ModelChangeRecord.entity_type == asset_type)
        if code:
            statement = statement.where(ModelChangeRecord.template_key == code)
        rows = self.session.scalars(
            statement.order_by(
                ModelChangeRecord.created_at.desc(), ModelChangeRecord.id.desc()
            )
        ).all()
        return [self._change_to_dict(row) for row in rows]

    def get_change(self, change_id: str) -> dict | None:
        record = self.session.get(ModelChangeRecord, change_id)
        return (
            self._change_to_dict(record)
            if record and record.entity_type in self._models
            else None
        )

    def create_draft(
        self,
        asset_type: str,
        definition: dict,
        change_reason: str,
        actor_subject: str,
        actor_name: str,
        restore_source: dict | None = None,
    ) -> dict:
        self._validate_governed_definition(asset_type, definition)
        code = str(definition.get("code") or "").strip()
        if not code:
            raise ValueError("治理资产编码不能为空")
        active = self._active_definition(asset_type, code)
        candidate_version = self._next_candidate_version(asset_type, code)
        config_hash = content_hash(definition)
        record = ModelChangeRecord(
            id=str(uuid4()),
            template_key=code,
            base_version=str(active.version) if active else "0",
            candidate_version=str(candidate_version),
            status="draft",
            entity_type=asset_type,
            config_json=deepcopy(definition),
            validation_json={"valid": True, "config_hash": config_hash},
            impact_json={"restore_source": deepcopy(restore_source)} if restore_source else {},
            change_reason=change_reason,
            created_by=actor_subject,
            created_by_name=actor_name,
        )
        self.session.add(record)
        return self._commit_change(
            record,
            f"{asset_type}_change_created",
            actor_name,
            {
                "code": code,
                "base_version": record.base_version,
                "candidate_version": record.candidate_version,
                "config_hash": config_hash,
                "restore_source": restore_source,
            },
        )

    def update_draft(
        self,
        change_id: str,
        expected_row_version: int,
        definition: dict,
        change_reason: str,
        actor_subject: str,
        actor_name: str,
        allow_admin: bool = False,
    ) -> dict:
        record = self._versioned_change(change_id, expected_row_version)
        if record.status != "draft":
            raise ValueError("只有草稿状态可以修改")
        if record.created_by != actor_subject and not allow_admin:
            raise PermissionError("只有草稿创建人可以修改")
        if str(definition.get("code") or "").strip() != record.template_key:
            raise ValueError("治理草稿不能修改资产编码")
        self._validate_governed_definition(record.entity_type, definition)
        replace_asset_config(record, definition)
        record.validation_json = {
            "valid": True,
            "config_hash": content_hash(definition),
        }
        record.change_reason = change_reason
        return self._commit_change(
            record,
            f"{record.entity_type}_change_updated",
            actor_name,
            {"config_hash": record.validation_json["config_hash"]},
        )

    def submit(
        self,
        change_id: str,
        expected_row_version: int,
        actor_subject: str,
        actor_name: str,
        allow_admin: bool = False,
    ) -> dict:
        record = self._versioned_change(change_id, expected_row_version)
        if record.status != "draft":
            raise ValueError("只有草稿状态可以提交审核")
        if record.created_by != actor_subject and not allow_admin:
            raise PermissionError("只有草稿创建人可以提交审核")
        if not record.validation_json.get("valid"):
            raise ValueError("治理配置校验未通过")
        self._assert_current_base(record)
        record.status = "pending_review"
        record.submitted_at = datetime.now(timezone.utc)
        return self._commit_change(
            record,
            f"{record.entity_type}_change_submitted",
            actor_name,
            {"candidate_version": record.candidate_version},
        )

    def review(
        self,
        change_id: str,
        expected_row_version: int,
        decision: str,
        comment: str,
        reviewer_subject: str,
        reviewer_name: str,
        effective_at: datetime | None = None,
    ) -> dict:
        record = self._versioned_change(change_id, expected_row_version)
        if record.status != "pending_review":
            raise ValueError("只有待审核状态可以执行复核")
        if record.created_by == reviewer_subject:
            raise PermissionError("配置创建人与复核人必须分离")
        now = datetime.now(timezone.utc)
        record.reviewed_by = reviewer_subject
        record.reviewed_by_name = reviewer_name
        record.reviewed_at = now
        record.review_comment = comment
        if decision == "reject":
            record.status = "rejected"
            return self._commit_change(
                record,
                f"{record.entity_type}_change_rejected",
                reviewer_name,
                {"comment": comment},
            )

        activation_time = _as_utc(effective_at) if effective_at else now
        if activation_time > now:
            record.status = "scheduled"
            record.effective_at = activation_time
            return self._commit_change(
                record,
                f"{record.entity_type}_change_scheduled",
                reviewer_name,
                {"comment": comment, "effective_at": activation_time.isoformat()},
            )
        self._assert_current_base(record)
        self._publish_change(record, reviewer_subject, reviewer_name)
        return self._change_to_dict(record)

    def activate_due(
        self,
        as_of: datetime,
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        activation_time = _as_utc(as_of)
        rows = list(
            self.session.scalars(
                select(ModelChangeRecord)
                .where(
                    ModelChangeRecord.entity_type.in_(tuple(self._models)),
                    ModelChangeRecord.status == "scheduled",
                    ModelChangeRecord.effective_at <= activation_time,
                )
                .order_by(ModelChangeRecord.effective_at, ModelChangeRecord.id)
            ).all()
        )
        results = []
        for row in rows:
            change_id = row.id
            try:
                self._assert_current_base(row)
                self._publish_change(row, actor_subject, actor_name)
                results.append({"change_id": change_id, "status": "published", "error": None})
            except (ConcurrentUpdateError, ValueError) as exc:
                self.session.rollback()
                stale = self.session.get(ModelChangeRecord, change_id)
                if stale and stale.status == "scheduled":
                    stale.status = "activation_failed"
                    stale.review_comment = f"{stale.review_comment or ''}\n激活失败：{exc}".strip()
                    self._commit_change(
                        stale,
                        f"{stale.entity_type}_change_activation_failed",
                        actor_name,
                        {"error": str(exc)},
                    )
                results.append({"change_id": change_id, "status": "failed", "error": str(exc)})
        return {
            "as_of": activation_time.isoformat(),
            "due_count": len(rows),
            "published_count": sum(item["status"] == "published" for item in results),
            "failed_count": sum(item["status"] == "failed" for item in results),
            "results": results,
        }

    def list_history(self, asset_type: str, code: str) -> list[dict]:
        model = self._model(asset_type)
        rows = self.session.scalars(
            select(model).where(model.code == code).order_by(model.version.desc())
        ).all()
        return [self._definition_to_dict(asset_type, row) for row in rows]

    def create_restore_draft(
        self,
        asset_type: str,
        code: str,
        version: int,
        change_reason: str,
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        model = self._model(asset_type)
        source = self.session.scalars(
            select(model).where(model.code == code, model.version == version)
        ).first()
        if source is None:
            raise LookupError("待恢复的历史版本不存在")
        if source.is_active:
            raise ValueError("目标版本已经是当前生效版本")
        return self.create_draft(
            asset_type,
            self._definition_config(asset_type, source),
            change_reason,
            actor_subject,
            actor_name,
            {"code": code, "version": version, "definition_id": source.id},
        )

    def _publish_change(
        self, record: ModelChangeRecord, actor_subject: str, actor_name: str
    ) -> None:
        definition = deepcopy(record.config_json)
        repository = self._repository(record.entity_type)
        if record.entity_type == "rule":
            repository.publish_governed_rule(definition, record, actor_subject, actor_name)
        elif record.entity_type == "rule_set":
            repository.publish_governed_rule_set(definition, record, actor_subject, actor_name)
        else:
            repository.publish_governed_pipeline(definition, record, actor_subject, actor_name)

    def _assert_current_base(self, record: ModelChangeRecord) -> None:
        active = self._active_definition(record.entity_type, record.template_key)
        if str(active.version if active else 0) != record.base_version:
            raise ConcurrentUpdateError("生效版本已变化，请基于最新版本重新创建草稿")

    def _active_definition(self, asset_type: str, code: str):
        model = self._model(asset_type)
        return self.session.scalars(
            select(model).where(model.code == code, model.is_active.is_(True))
        ).first()

    def _next_candidate_version(self, asset_type: str, code: str) -> int:
        model = self._model(asset_type)
        definition_versions = list(
            self.session.scalars(select(model.version).where(model.code == code)).all()
        )
        candidate_versions = list(
            self.session.scalars(
                select(ModelChangeRecord.candidate_version).where(
                    ModelChangeRecord.entity_type == asset_type,
                    ModelChangeRecord.template_key == code,
                )
            ).all()
        )
        numeric = [int(value) for value in candidate_versions if str(value).isdigit()]
        return max([0, *definition_versions, *numeric]) + 1

    def _versioned_change(
        self, change_id: str, expected_row_version: int
    ) -> ModelChangeRecord:
        record = self.session.get(ModelChangeRecord, change_id)
        if not record or record.entity_type not in self._models:
            raise LookupError("规则中心治理变更不存在")
        if record.row_version != expected_row_version:
            raise ConcurrentUpdateError(
                f"治理变更版本已变化，当前版本为 {record.row_version}"
            )
        return record

    def _repository(self, asset_type: str):
        self._ensure_asset_type(asset_type)
        if asset_type == "rule":
            return RuleDefinitionRepository(self.session)
        if asset_type == "rule_set":
            return RuleSetDefinitionRepository(self.session)
        return DecisionPipelineRepository(self.session)

    def _validate_governed_definition(self, asset_type: str, definition: dict) -> None:
        self._ensure_asset_type(asset_type)
        if asset_type == "rule":
            RuleDefinitionRepository(self.session)._validate(definition)
            return
        if asset_type == "rule_set":
            rule_codes = definition.get("rule_codes")
            if not isinstance(rule_codes, list) or not rule_codes:
                raise ValueError("规则集至少需要引用一条规则")
            normalized = [str(code).strip() for code in rule_codes]
            if any(not code for code in normalized):
                raise ValueError("规则集不能包含空规则引用")
            if len(normalized) != len(set(normalized)):
                raise ValueError("规则集不能重复引用同一规则")
            self._assert_active_or_draft_dependencies("rule", normalized, "规则集")
            return

        stages = definition.get("stages_json")
        if not isinstance(stages, list) or not stages:
            raise ValueError("决策管线至少需要一个阶段")
        if not isinstance(stages[0], dict) or stages[0].get("stage_type") != "scoring":
            raise ValueError("决策管线必须以 scoring 阶段开始")
        supported = DecisionPipelineRepository.supported_stage_types
        references = []
        for stage in stages:
            if not isinstance(stage, dict):
                raise ValueError("决策管线阶段必须是对象")
            stage_type = str(stage.get("stage_type") or "").strip()
            if stage_type not in supported:
                raise ValueError(f"不支持的决策管线阶段: {stage_type or '<empty>'}")
            if "rule_set_code" in stage:
                code = str(stage.get("rule_set_code") or "").strip()
                if not code:
                    raise ValueError("决策管线不能包含空规则集引用")
                references.append(code)
        if len(references) != len(set(references)):
            raise ValueError("决策管线不能重复引用同一规则集")
        self._assert_active_or_draft_dependencies("rule_set", references, "决策管线")

    def _assert_active_or_draft_dependencies(
        self, asset_type: str, codes: list[str], owner_label: str
    ) -> None:
        if not codes:
            return
        model = self._models[asset_type]
        available = set(
            self.session.scalars(
                select(model.code).where(
                    model.code.in_(codes),
                    model.status == "published",
                    model.is_active.is_(True),
                )
            ).all()
        )
        available.update(
            self.session.scalars(
                select(ModelChangeRecord.template_key).where(
                    ModelChangeRecord.entity_type == asset_type,
                    ModelChangeRecord.template_key.in_(codes),
                    ModelChangeRecord.status.in_(("draft", "package_draft")),
                )
            ).all()
        )
        missing = [code for code in codes if code not in available]
        if missing:
            raise ValueError(
                f"{owner_label}引用了未发布且无有效草稿的依赖: {', '.join(missing)}"
            )

    def _model(self, asset_type: str):
        self._ensure_asset_type(asset_type)
        return self._models[asset_type]

    def _ensure_asset_type(self, asset_type: str) -> None:
        if asset_type not in self._models:
            raise ValueError("不支持的规则中心资产类型")

    def _commit_change(
        self,
        record: ModelChangeRecord,
        event_type: str,
        actor_name: str,
        payload: dict,
    ) -> dict:
        try:
            self.session.flush()
            self.audit.append(
                "rule_center_change", record.id, event_type, actor_name, payload
            )
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("规则中心治理变更发生并发冲突，请刷新后重试") from exc
        self.session.refresh(record)
        return self._change_to_dict(record)

    @staticmethod
    def _change_to_dict(record: ModelChangeRecord) -> dict:
        return {
            **_model_change_to_dict(record),
            "asset_type": record.entity_type,
            "code": record.template_key,
            "restore_source": deepcopy((record.impact_json or {}).get("restore_source")),
        }

    @staticmethod
    def _definition_config(asset_type: str, record) -> dict:
        if asset_type == "rule":
            return {
                "code": record.code,
                "name": record.name,
                "rule_type": record.rule_type,
                "category": record.category,
                "enabled": record.enabled,
                "conditions_json": deepcopy(record.conditions_json),
                "condition_relation": record.condition_relation,
                "actions_json": deepcopy(record.actions_json),
                "priority": record.priority,
            }
        if asset_type == "rule_set":
            return {
                "code": record.code,
                "name": record.name,
                "rule_codes": deepcopy(record.rule_codes),
                "evaluation_strategy": record.evaluation_strategy,
            }
        return {
            "code": record.code,
            "name": record.name,
            "stages_json": deepcopy(record.stages_json),
        }

    @classmethod
    def _definition_to_dict(cls, asset_type: str, record) -> dict:
        return {
            "id": record.id,
            "asset_type": asset_type,
            "code": record.code,
            "version": record.version,
            "status": record.status,
            "is_active": record.is_active,
            "created_by": record.created_by,
            "created_at": record.created_at.isoformat() if record.created_at else None,
            "config": cls._definition_config(asset_type, record),
        }


class RuleCenterReplayDatasetRepository:
    """Create replay datasets and append immutable, validated sample snapshots."""

    _required_paths = ("id", "name", "counterparty_type")
    _sensitive_keys = {
        "bank_account", "bank_card", "contact_name", "email", "id_card",
        "identity_number", "mobile", "passport", "phone", "wechat",
    }

    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def list_datasets(self, tenant_id: str) -> list[dict]:
        rows = self.session.scalars(
            select(RuleCenterReplayDataset).where(
                RuleCenterReplayDataset.tenant_id == tenant_id
            ).order_by(
                RuleCenterReplayDataset.created_at.desc(), RuleCenterReplayDataset.code
            )
        ).all()
        return [self._dataset_to_dict(row) for row in rows]

    def list_quality_sources(self, tenant_id: str) -> list[dict]:
        rows = self.session.scalars(
            select(CounterpartyImportBatchRecord).where(
                CounterpartyImportBatchRecord.tenant_id == tenant_id,
                CounterpartyImportBatchRecord.status == "committed",
            ).order_by(
                CounterpartyImportBatchRecord.committed_at.desc(),
                CounterpartyImportBatchRecord.created_at.desc(),
            )
        ).all()
        sources = []
        for row in rows:
            try:
                verified = self._verified_quality_source(tenant_id, row.id)
                sources.append({**verified["public"], "eligible": True, "ineligible_reason": None})
            except ValueError as exc:
                quality = deepcopy(row.quality_report_json or {})
                sources.append({
                    "id": row.id,
                    "import_key": row.import_key,
                    "file_name": row.file_name,
                    "committed_at": row.committed_at.isoformat() if row.committed_at else None,
                    "total_count": row.total_count,
                    "contract_version": quality.get("contract_version"),
                    "quality_report_hash": quality.get("report_hash"),
                    "eligible": False,
                    "ineligible_reason": str(exc),
                })
        return sources

    def verified_quality_source(self, tenant_id: str, batch_id: str) -> dict:
        return self._verified_quality_source(tenant_id, batch_id)

    def latest_quality_source_for_counterparty(
        self, tenant_id: str, counterparty_id: str, profile_hash: str
    ) -> dict | None:
        rows = self.session.scalars(
            select(CounterpartyImportBatchRecord).where(
                CounterpartyImportBatchRecord.tenant_id == tenant_id,
                CounterpartyImportBatchRecord.status == "committed",
            ).order_by(
                CounterpartyImportBatchRecord.committed_at.desc(),
                CounterpartyImportBatchRecord.created_at.desc(),
            )
        ).all()
        for row in rows:
            try:
                verified = self._verified_quality_source(tenant_id, row.id)
            except ValueError:
                continue
            if verified["profile_hashes"].get(counterparty_id) == profile_hash:
                return verified
        return None

    @staticmethod
    def quality_profile_hash(value: dict) -> str:
        return content_hash({
            "id": value.get("counterparty_id") or value.get("id"),
            "name": value.get("name"),
            "credit_code": value.get("credit_code"),
            "counterparty_type": value.get("counterparty_type"),
            "industry": value.get("industry", "general"),
            "cooperation_status": value.get("cooperation_status", "pending"),
            "is_key_counterparty": bool(value.get("is_key_counterparty", False)),
            "requested_limit": float(value.get("requested_limit") or 0),
            "current_limit": float(value.get("current_limit") or 0),
            "current_payment_term_days": int(value.get("current_payment_term_days") or 0),
            "current_rating": value.get("current_rating"),
            "current_segment": value.get("current_segment"),
            "external": deepcopy(value.get("external") or {}),
            "internal": deepcopy(value.get("internal") or {}),
            "financial": deepcopy(value.get("financial") or {}),
            "extensions": deepcopy(value.get("extensions") or {}),
        })

    def create_dataset(
        self, tenant_id: str, code: str, name: str, description: str, actor_subject: str, actor_name: str
    ) -> dict:
        normalized_code = code.strip().upper()
        if self.session.scalars(
            select(RuleCenterReplayDataset).where(
                RuleCenterReplayDataset.tenant_id == tenant_id,
                RuleCenterReplayDataset.code == normalized_code,
            )
        ).first():
            raise ValueError("回放数据集编码已存在")
        record = RuleCenterReplayDataset(
            id=str(uuid4()), tenant_id=tenant_id, code=normalized_code, name=name.strip(),
            description=description.strip(), status="active",
            created_by=actor_subject, created_by_name=actor_name,
        )
        self.session.add(record)
        self.session.flush()
        self.audit.append(
            "rule_center_replay_dataset", record.id, "rule_center_replay_dataset_created",
            actor_name, {"tenant_id": tenant_id, "code": record.code, "name": record.name},
        )
        self.session.commit()
        self.session.refresh(record)
        return self._dataset_to_dict(record)

    def list_snapshots(self, tenant_id: str, dataset_id: str | None = None) -> list[dict]:
        statement = select(RuleCenterReplayDatasetSnapshot).where(
            RuleCenterReplayDatasetSnapshot.tenant_id == tenant_id
        )
        if dataset_id:
            if self._dataset(tenant_id, dataset_id) is None:
                raise LookupError("回放数据集不存在")
            statement = statement.where(RuleCenterReplayDatasetSnapshot.dataset_id == dataset_id)
        rows = self.session.scalars(
            statement.order_by(
                RuleCenterReplayDatasetSnapshot.created_at.desc(),
                RuleCenterReplayDatasetSnapshot.version.desc(),
            )
        ).all()
        return [self._snapshot_to_dict(row) for row in rows]

    def get_snapshot_for_analysis(self, tenant_id: str, snapshot_id: str) -> dict:
        record = self._snapshot(tenant_id, snapshot_id)
        if record is None:
            raise LookupError("回放数据集快照不存在")
        if self.snapshot_content_hash(record) != record.content_hash:
            raise ValueError("回放数据集快照内容哈希校验失败")
        dataset = self._dataset(tenant_id, record.dataset_id)
        if dataset is None:
            raise LookupError("回放数据集不存在")
        return {
            **self._snapshot_to_dict(record),
            "dataset_code": dataset.code,
            "dataset_name": dataset.name,
            "samples": deepcopy(record.samples_json or []),
        }

    @classmethod
    def _validated_label_evidence(cls, payload: dict, as_of: date) -> dict | None:
        """Validate provenance metadata without inferring customer truth.

        The API schema checks shape and types.  These checks bind the
        declaration to the immutable snapshot's time cut and classification,
        so a later report cannot silently reinterpret synthetic or internally
        derived labels as customer outcomes.
        """
        return normalize_label_evidence(
            payload.get("label_evidence"),
            as_of=as_of,
            data_classification=payload.get("data_classification"),
        )

    def import_snapshot(
        self,
        tenant_id: str,
        dataset_id: str,
        payload: dict,
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        dataset = self._dataset(tenant_id, dataset_id)
        if dataset is None:
            raise LookupError("回放数据集不存在")
        if dataset.status != "active":
            raise ValueError("只有启用中的回放数据集可以导入快照")
        records = deepcopy(payload["records"])
        mapping = deepcopy(payload.get("field_mapping") or {})
        validation_purpose = payload.get("validation_purpose") or "development_replay"
        label_evidence = self._validated_label_evidence(payload, payload["as_of_date"])
        if payload["data_classification"] == "synthetic" and label_evidence and label_evidence["provenance"] != "synthetic":
            raise ValueError("合成数据只能声明 synthetic 标签来源")
        if payload["data_classification"] == "deidentified" and label_evidence and label_evidence["provenance"] == "synthetic":
            raise ValueError("已脱敏客户数据不能声明 synthetic 标签来源")
        quality_source = (
            self._verified_quality_source(tenant_id, payload["counterparty_import_batch_id"])
            if payload.get("counterparty_import_batch_id") else None
        )
        if len(mapping) > 500:
            raise ValueError("字段映射最多包含 500 项")
        if any(not target.strip() or not source.strip() for target, source in mapping.items()):
            raise ValueError("字段映射路径不能为空")

        source_hash = content_hash({
            "source_name": payload["source_name"], "schema_version": payload["schema_version"],
            "as_of_date": payload["as_of_date"], "field_mapping": mapping,
            "label_field": payload.get("label_field"),
            "observed_at_field": payload.get("observed_at_field"),
            "counterparty_import_batch_id": payload.get("counterparty_import_batch_id"),
            "validation_purpose": validation_purpose,
            "business_definition_reference": payload.get("business_definition_reference"),
            "label_evidence": label_evidence,
            "records": records,
        })
        duplicate = self.session.scalars(
            select(RuleCenterReplayDatasetSnapshot).where(
                RuleCenterReplayDatasetSnapshot.dataset_id == dataset_id,
                RuleCenterReplayDatasetSnapshot.tenant_id == tenant_id,
                RuleCenterReplayDatasetSnapshot.source_hash == source_hash,
            )
        ).first()
        if duplicate:
            raise ValueError(f"相同源数据已固化为快照 v{duplicate.version}")

        canonical_rows: list[dict] = []
        sample_ids: set[str] = set()
        sensitive_hits: set[str] = set()
        label_counts: dict[str, int] = {}
        label_present = observed_present = 0
        all_paths: set[str] = set(mapping) if mapping else set()
        path_counts: dict[str, int] = {}
        as_of = payload["as_of_date"]

        for index, source in enumerate(records, start=1):
            if not isinstance(source, dict):
                raise ValueError(f"第 {index} 条样本必须是对象")
            flat_source = flatten_payload(source)
            sensitive_hits.update(
                path for path, value in flat_source.items()
                if value not in (None, "", []) and path.rsplit(".", 1)[-1].lower() in self._sensitive_keys
            )
            if mapping:
                fields = []
                for target, source_path in mapping.items():
                    value = self._path_value(source, source_path)
                    if value is not None:
                        fields.append({"field_path": target, "value": deepcopy(value)})
                canonical = unflatten_fields(fields)
            else:
                canonical = deepcopy(source)
            flat_canonical = flatten_payload(canonical)
            all_paths.update(flat_canonical)
            for path, value in flat_canonical.items():
                if value not in (None, "", []):
                    path_counts[path] = path_counts.get(path, 0) + 1
            missing = [path for path in self._required_paths if self._path_value(canonical, path) in (None, "")]
            if missing:
                raise ValueError(f"第 {index} 条样本缺少必填字段：{', '.join(missing)}")
            sample_id = str(self._path_value(canonical, "id"))
            if sample_id in sample_ids:
                raise ValueError(f"样本 ID 重复：{sample_id}")
            sample_ids.add(sample_id)

            label = self._path_value(source, payload.get("label_field"))
            if label not in (None, ""):
                label_present += 1
                label_counts[str(label)] = label_counts.get(str(label), 0) + 1
            observed_at = self._path_value(source, payload.get("observed_at_field"))
            observed_iso = None
            if observed_at not in (None, ""):
                observed_date = self._parse_date(observed_at, index)
                if observed_date > as_of:
                    raise ValueError(f"第 {index} 条样本观察时间晚于数据集时间截面")
                observed_present += 1
                observed_iso = observed_date.isoformat()
            canonical_rows.append({
                "sample": canonical,
                "label": deepcopy(label),
                "observed_at": observed_iso,
            })

        if sensitive_hits:
            raise ValueError(f"脱敏检查失败，发现敏感字段：{', '.join(sorted(sensitive_hits)[:10])}")
        source_evidence: dict = {}
        if quality_source:
            unmatched = sorted(sample_ids - quality_source["counterparty_ids"])
            if unmatched:
                raise ValueError(
                    f"回放样本不属于绑定的客商导入批次：{', '.join(unmatched[:10])}"
                )
            source_evidence = {
                "schema_version": "replay-source-quality-evidence-v1",
                "status": "verified",
                "counterparty_import": quality_source["public"],
                "sample_linkage": {
                    "matched_count": len(sample_ids),
                    "source_subject_count": len(quality_source["counterparty_ids"]),
                    "sample_ids_hash": content_hash(sorted(sample_ids)),
                },
            }
        sample_count = len(canonical_rows)
        field_coverage = [
            {
                "path": path,
                "present_count": path_counts.get(path, 0),
                "coverage_rate": round(path_counts.get(path, 0) / sample_count, 6),
            }
            for path in sorted(all_paths)
        ]
        overall_rate = round(
            sum(item["coverage_rate"] for item in field_coverage) / len(field_coverage), 6
        ) if field_coverage else 0
        coverage = {
            "overall_field_coverage_rate": overall_rate,
            "field_coverage": field_coverage,
            "required_fields": [
                {
                    "path": path,
                    "present_count": path_counts.get(path, 0),
                    "coverage_rate": round(path_counts.get(path, 0) / sample_count, 6),
                }
                for path in self._required_paths
            ],
            "label_coverage_rate": round(label_present / sample_count, 6),
            "label_distribution": label_counts,
            "observed_at_coverage_rate": round(observed_present / sample_count, 6),
            "deidentification": {
                "passed": True, "scanned_field_count": len(set().union(*(flatten_payload(row) for row in records))),
                "sensitive_fields": [], "data_classification": payload["data_classification"],
            },
            "time_travel_check": {"passed": True, "future_observation_count": 0},
        }
        labels_complete = bool(payload.get("label_field")) and label_present == sample_count
        observations_complete = bool(payload.get("observed_at_field")) and observed_present == sample_count
        quality_evidence_passed = bool(source_evidence)
        business_definition_confirmed = bool(payload.get("business_definition_reference"))
        label_evidence_complete = bool(label_evidence and label_evidence["provenance"] in {"customer_confirmed", "customer_system"})
        label_evidence_status = (
            label_evidence["provenance"] if label_evidence else "missing"
        )
        customer_validation_candidate = all((
            validation_purpose == "customer_validation",
            payload["data_classification"] == "deidentified",
            quality_evidence_passed,
            labels_complete,
            observations_complete,
            business_definition_confirmed,
            label_evidence_complete,
        ))
        readiness_reasons = []
        if not quality_evidence_passed:
            readiness_reasons.append("DATA_QUALITY_EVIDENCE_MISSING")
        if not labels_complete:
            readiness_reasons.append("LABEL_COVERAGE_INCOMPLETE")
        if not observations_complete:
            readiness_reasons.append("OBSERVATION_TIME_INCOMPLETE")
        if payload["data_classification"] == "synthetic":
            readiness_reasons.append("SYNTHETIC_DATA")
        if not business_definition_confirmed:
            readiness_reasons.append("BUSINESS_DEFINITION_UNCONFIRMED")
        if not label_evidence:
            readiness_reasons.append("LABEL_EVIDENCE_MISSING")
        elif not label_evidence_complete:
            readiness_reasons.append("LABEL_EVIDENCE_NOT_CUSTOMER_VERIFIED")
        coverage["readiness"] = {
            "schema_version": "replay-validation-readiness-v1",
            "validation_purpose": validation_purpose,
            "replay_ready": True,
            "data_quality_evidence": "passed" if quality_evidence_passed else "not_bound",
            "label_evidence": "complete" if labels_complete else "unavailable_or_incomplete",
            "label_provenance": label_evidence_status,
            "customer_label_confirmed": label_evidence_status == "customer_confirmed",
            "observation_evidence": "complete" if observations_complete else "unavailable_or_incomplete",
            "business_definition": "referenced" if business_definition_confirmed else "unconfirmed",
            "evidence_level": "supervised_candidate" if customer_validation_candidate else "non_supervised",
            "customer_validation_candidate": customer_validation_candidate,
            "reasons": readiness_reasons,
        }
        coverage["label_evidence"] = label_evidence
        latest_version = int(self.session.scalar(
            select(func.max(RuleCenterReplayDatasetSnapshot.version)).where(
                RuleCenterReplayDatasetSnapshot.dataset_id == dataset_id
                , RuleCenterReplayDatasetSnapshot.tenant_id == tenant_id
            )
        ) or 0)
        version = latest_version + 1
        hash_payload = {
            "tenant_id": tenant_id, "dataset_id": dataset_id, "version": version,
            "source_name": payload["source_name"], "schema_version": payload["schema_version"],
            "as_of_date": as_of, "evidence_reference": payload["evidence_reference"],
            "data_classification": payload["data_classification"], "field_mapping": mapping,
            "label_field": payload.get("label_field"),
            "observed_at_field": payload.get("observed_at_field"),
            "samples": canonical_rows, "coverage": coverage, "source_hash": source_hash,
        }
        if source_evidence:
            hash_payload["source_evidence"] = source_evidence
        record = RuleCenterReplayDatasetSnapshot(
            id=str(uuid4()), tenant_id=tenant_id, dataset_id=dataset_id, version=version,
            source_name=payload["source_name"], schema_version=payload["schema_version"],
            as_of_date=as_of, evidence_reference=payload["evidence_reference"],
            data_classification=payload["data_classification"], field_mapping_json=mapping,
            label_field=payload.get("label_field"), observed_at_field=payload.get("observed_at_field"),
            sample_count=sample_count, samples_json=canonical_rows, coverage_json=coverage,
            source_evidence_json=source_evidence,
            source_hash=source_hash, content_hash=content_hash(hash_payload),
            created_by=actor_subject, created_by_name=actor_name,
        )
        self.session.add(record)
        self.session.flush()
        self.audit.append(
            "rule_center_replay_dataset", dataset_id, "rule_center_replay_snapshot_imported",
            actor_name, {"tenant_id": tenant_id, "snapshot_id": record.id, "version": version, "sample_count": sample_count, "content_hash": record.content_hash, "quality_report_hash": (quality_source or {}).get("public", {}).get("quality_report_hash"), "evidence_level": coverage["readiness"]["evidence_level"]},
        )
        self.session.commit()
        self.session.refresh(record)
        return self._snapshot_to_dict(record)

    @staticmethod
    def snapshot_content_hash(record: RuleCenterReplayDatasetSnapshot) -> str:
        payload = {
            "tenant_id": record.tenant_id, "dataset_id": record.dataset_id, "version": record.version,
            "source_name": record.source_name, "schema_version": record.schema_version,
            "as_of_date": record.as_of_date, "evidence_reference": record.evidence_reference,
            "data_classification": record.data_classification,
            "field_mapping": record.field_mapping_json,
            "label_field": record.label_field, "observed_at_field": record.observed_at_field,
            "samples": record.samples_json, "coverage": record.coverage_json,
            "source_hash": record.source_hash,
        }
        if record.source_evidence_json:
            payload["source_evidence"] = record.source_evidence_json
        return content_hash(payload)

    def _verified_quality_source(self, tenant_id: str, batch_id: str) -> dict:
        record = self.session.scalars(select(CounterpartyImportBatchRecord).where(
            CounterpartyImportBatchRecord.tenant_id == tenant_id,
            CounterpartyImportBatchRecord.id == batch_id,
        )).first()
        if record is None:
            raise LookupError("客商导入质量证据不存在")
        if record.status != "committed":
            raise ValueError("客商导入批次尚未原子提交")
        quality = deepcopy(record.quality_report_json or {})
        report_hash = quality.pop("report_hash", None)
        if quality.get("schema_version") != "counterparty-import-quality-v2":
            raise ValueError("客商导入批次没有当前版本的质量报告")
        if not report_hash or content_hash(quality) != report_hash:
            raise ValueError("客商导入质量报告哈希校验失败")
        if quality.get("status") != "passed" or not (quality.get("gate") or {}).get("passed"):
            raise ValueError("客商导入质量门禁未通过")
        frozen = {
            "tenant_id": record.tenant_id,
            "import_key": record.import_key,
            "source_hash": record.source_hash,
            "duplicate_strategy": record.duplicate_strategy,
            "field_mapping": record.field_mapping_json,
            "quality_report": record.quality_report_json,
            "normalized_rows": record.normalized_rows_json,
            "row_receipts": record.row_receipts_json,
            "counts": {
                "total": record.total_count,
                "valid": record.valid_count,
                "invalid": record.invalid_count,
                "create": record.create_count,
                "update": record.update_count,
                "skip": record.skip_count,
            },
        }
        if content_hash(frozen) != record.preview_hash:
            raise ValueError("客商导入预检证据哈希校验失败")
        counterparty_ids = {
            str(row.get("counterparty_id") or row.get("id"))
            for row in (record.normalized_rows_json or [])
            if row and (row.get("counterparty_id") or row.get("id"))
        }
        if not counterparty_ids:
            raise ValueError("客商导入批次没有可绑定的主体")
        profile_hashes = {
            str(row.get("counterparty_id") or row.get("id")): self.quality_profile_hash(row)
            for row in (record.normalized_rows_json or [])
            if row and (row.get("counterparty_id") or row.get("id"))
        }
        return {
            "public": {
                "id": record.id,
                "import_key": record.import_key,
                "file_name": record.file_name,
                "committed_at": record.committed_at.isoformat() if record.committed_at else None,
                "total_count": record.total_count,
                "contract_version": quality["contract_version"],
                "quality_report_hash": report_hash,
                "source_hash": record.source_hash,
                "preview_hash": record.preview_hash,
            },
            "counterparty_ids": counterparty_ids,
            "profile_hashes": profile_hashes,
        }

    @staticmethod
    def _path_value(value: dict, path: str | None):
        if not path:
            return None
        current = value
        for part in path.split("."):
            if not isinstance(current, dict) or part not in current:
                return None
            current = current[part]
        return current

    @staticmethod
    def _parse_date(value, index: int) -> date:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
        except ValueError as exc:
            raise ValueError(f"第 {index} 条样本观察时间格式无效") from exc

    def _dataset_to_dict(self, record: RuleCenterReplayDataset) -> dict:
        latest = self.session.scalars(
            select(RuleCenterReplayDatasetSnapshot)
            .where(
                RuleCenterReplayDatasetSnapshot.tenant_id == record.tenant_id,
                RuleCenterReplayDatasetSnapshot.dataset_id == record.id,
            )
            .order_by(RuleCenterReplayDatasetSnapshot.version.desc())
        ).first()
        return {
            "id": record.id, "tenant_id": record.tenant_id, "code": record.code, "name": record.name,
            "description": record.description, "status": record.status,
            "latest_snapshot": self._snapshot_to_dict(latest) if latest else None,
            "created_by": record.created_by, "created_by_name": record.created_by_name,
            "created_at": record.created_at.isoformat() if record.created_at else None,
        }

    @staticmethod
    def _snapshot_to_dict(record: RuleCenterReplayDatasetSnapshot) -> dict:
        return {
            "id": record.id, "tenant_id": record.tenant_id, "dataset_id": record.dataset_id, "version": record.version,
            "source_name": record.source_name, "schema_version": record.schema_version,
            "as_of_date": record.as_of_date.isoformat(),
            "evidence_reference": record.evidence_reference,
            "data_classification": record.data_classification,
            "field_mapping": deepcopy(record.field_mapping_json),
            "label_field": record.label_field, "observed_at_field": record.observed_at_field,
            "sample_count": record.sample_count, "coverage": deepcopy(record.coverage_json),
            "label_evidence": deepcopy((record.coverage_json or {}).get("label_evidence")),
            "source_evidence": deepcopy(record.source_evidence_json or {}),
            "source_hash": record.source_hash, "content_hash": record.content_hash,
            "created_by": record.created_by, "created_by_name": record.created_by_name,
            "created_at": record.created_at.isoformat() if record.created_at else None,
        }

    def _dataset(self, tenant_id: str, dataset_id: str) -> RuleCenterReplayDataset | None:
        return self.session.scalars(select(RuleCenterReplayDataset).where(
            RuleCenterReplayDataset.tenant_id == tenant_id,
            RuleCenterReplayDataset.id == dataset_id,
        )).first()

    def _snapshot(self, tenant_id: str, snapshot_id: str) -> RuleCenterReplayDatasetSnapshot | None:
        return self.session.scalars(select(RuleCenterReplayDatasetSnapshot).where(
            RuleCenterReplayDatasetSnapshot.tenant_id == tenant_id,
            RuleCenterReplayDatasetSnapshot.id == snapshot_id,
        )).first()


class RuleCenterReplayComparisonRepository:
    """Run reproducible champion/challenger validation on one immutable snapshot."""

    _score_bins = tuple(range(0, 101, 10))

    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def list_runs(self, tenant_id: str) -> list[dict]:
        rows = self.session.scalars(
            select(RuleCenterReplayComparisonRun).where(
                RuleCenterReplayComparisonRun.tenant_id == tenant_id
            ).order_by(
                RuleCenterReplayComparisonRun.created_at.desc(),
                RuleCenterReplayComparisonRun.id.desc(),
            )
        ).all()
        return [self._to_dict(row) for row in rows]

    def list_exceptions(self, tenant_id: str, comparison_run_id: str) -> list[dict]:
        if self._comparison(tenant_id, comparison_run_id) is None:
            raise LookupError("双模型比较运行不存在")
        rows = self.session.scalars(
            select(RuleCenterReplayComparisonException).where(
                RuleCenterReplayComparisonException.comparison_run_id == comparison_run_id,
                RuleCenterReplayComparisonException.tenant_id == tenant_id,
            ).order_by(
                RuleCenterReplayComparisonException.created_at.desc(),
                RuleCenterReplayComparisonException.id.desc(),
            )
        ).all()
        return [self._exception_to_dict(row) for row in rows]

    def run(self, tenant_id: str, payload: dict, demo_repository: DemoRepository,
            model_repository: ModelGovernanceRepository,
            actor_subject: str, actor_name: str) -> dict:
        from backend.tenant_asset_repository import TenantAssetRepository
        from backend.tenant_runtime_assets import TenantRuntimeAssetResolver

        snapshot = self.session.scalars(select(RuleCenterReplayDatasetSnapshot).where(
            RuleCenterReplayDatasetSnapshot.tenant_id == tenant_id,
            RuleCenterReplayDatasetSnapshot.id == payload["dataset_snapshot_id"],
        )).first()
        if snapshot is None:
            raise LookupError("历史回放数据集快照不存在")
        if RuleCenterReplayDatasetRepository.snapshot_content_hash(snapshot) != snapshot.content_hash:
            raise ValueError("历史回放数据集快照哈希不一致")
        if payload.get("require_quality_evidence"):
            readiness = (snapshot.coverage_json or {}).get("readiness") or {}
            if readiness.get("data_quality_evidence") != "passed":
                raise ValueError("当前双模型验证要求已通过的数据合同质量证据，请先绑定合格客商导入批次")
        dataset = self.session.scalars(select(RuleCenterReplayDataset).where(
            RuleCenterReplayDataset.tenant_id == tenant_id,
            RuleCenterReplayDataset.id == snapshot.dataset_id,
        )).first()
        if dataset is None or dataset.status != "active":
            raise ValueError("历史回放数据集不可用")
        resolver = TenantRuntimeAssetResolver(TenantAssetRepository(self.session), demo_repository)

        challenger_change = None
        if payload.get("challenger_change_id"):
            challenger_change = self.session.get(ModelChangeRecord, payload["challenger_change_id"])
            if challenger_change is None or challenger_change.entity_type != "model":
                raise LookupError("Challenger 模型变更单不存在")
            if challenger_change.status != "draft":
                raise ValueError("只有草稿模型变更单可以生成候选比较证据")
            if challenger_change.template_key != payload["challenger_model_key"] or payload["champion_model_key"] != challenger_change.template_key:
                raise ValueError("Champion、Challenger 与模型变更单模板不一致")
            if not challenger_change.validation_json.get("valid"):
                raise ValueError("Challenger 候选配置校验未通过")
            champion_config = model_repository.get_config(
                demo_repository, challenger_change.template_key, challenger_change.base_version
            )
            challenger_config = _materialize_model_runtime_defaults(deepcopy(challenger_change.config_json))
            challenger_config["version"] = challenger_change.candidate_version
        else:
            champion_config = model_repository.get_config(demo_repository, payload["champion_model_key"])
            challenger_config = model_repository.get_config(demo_repository, payload["challenger_model_key"])
        if champion_config is None:
            raise LookupError("Champion 模型不存在")
        if challenger_config is None:
            raise LookupError("Challenger 模型不存在")
        champion_assets = self._resolve_side_assets(
            resolver,
            tenant_id,
            payload["champion_model_key"],
            champion_config,
            str(champion_config["version"]),
            payload.get("champion_pipeline_code"),
            allow_historical=bool(challenger_change),
        )
        challenger_assets = (
            resolver.resolve_config_graph(
                tenant_id,
                payload["challenger_model_key"],
                challenger_change.config_json,
                challenger_change.candidate_version,
                source_scope="governance_candidate",
                asset_id=challenger_change.id,
                pipeline_code=payload.get("challenger_pipeline_code"),
                allow_historical=True,
            )
            if challenger_change
            else self._resolve_side_assets(
                resolver,
                tenant_id,
                payload["challenger_model_key"],
                challenger_config,
                str(challenger_config["version"]),
                payload.get("challenger_pipeline_code"),
            )
        )
        champion_config = deepcopy(champion_assets["model"]["config"])
        challenger_config = deepcopy(challenger_assets["model"]["config"])
        champion_code, champion_pipeline_version = self._asset_pipeline_pin(champion_assets)
        challenger_code, challenger_pipeline_version = self._asset_pipeline_pin(challenger_assets)

        entries = deepcopy((snapshot.samples_json or [])[: payload["sample_limit"]])
        if not entries:
            raise ValueError("回放样本不能为空")
        details: list[dict] = []
        failures = {"champion": 0, "challenger": 0}
        for entry in entries:
            sample = deepcopy(entry.get("sample") or {})
            outputs = {}
            for side, config, assets in (
                ("champion", champion_config, champion_assets),
                ("challenger", challenger_config, challenger_assets),
            ):
                try:
                    result = resolver.execute_rating(deepcopy(sample), assets)
                except Exception as exc:  # Keep per-sample evidence even when one model fails.
                    result = {"ok": False, "error": str(exc)}
                if not result or not result.get("ok"):
                    failures[side] += 1
                outputs[side] = self._result_summary(
                    result, self._score_scale(config)
                )
            details.append({
                "sample_id": str(sample.get("id", "")),
                "segment": str(RuleCenterReplayDatasetRepository._path_value(sample, payload["segment_field"]) or "N/A"),
                "label": entry.get("label"),
                **outputs,
            })

        count = len(details)
        if any(value / count > payload["max_execution_failure_rate"] for value in failures.values()):
            raise ValueError(
                f"模型执行失败率超过阈值：Champion {failures['champion'] / count:.1%}，"
                f"Challenger {failures['challenger'] / count:.1%}"
            )
        evidence_level = "labeled" if any(row["label"] not in (None, "") for row in details) else "unlabeled"
        metrics = self._metrics(details, failures, payload, evidence_level)
        config = {
            "sample_limit": payload["sample_limit"],
            "max_execution_failure_rate": payload["max_execution_failure_rate"],
            "positive_labels": payload["positive_labels"],
            "positive_admissions": payload["positive_admissions"],
            "score_comparison_basis": "standardized_0_100",
            "score_scales": {
                "champion": self._score_scale(champion_config),
                "challenger": self._score_scale(challenger_config),
            },
            "thresholds": {
                "max_psi": payload["max_psi"],
                "max_rating_change_rate": payload["max_rating_change_rate"],
                "max_admission_change_rate": payload["max_admission_change_rate"],
                "max_absolute_average_score_delta": payload["max_absolute_average_score_delta"],
                "max_segment_absolute_score_delta": payload["max_segment_absolute_score_delta"],
                "max_ks_drop": payload["max_ks_drop"],
                "require_labeled_evidence": payload["require_labeled_evidence"],
                "require_quality_evidence": bool(payload.get("require_quality_evidence", False)),
            },
        }
        pinned = {
            "champion": {"model_key": payload["champion_model_key"], "model_version": champion_config["version"], "pipeline_code": champion_code, "pipeline_version": champion_pipeline_version},
            "challenger": {"model_key": payload["challenger_model_key"], "model_version": challenger_config["version"], "pipeline_code": challenger_code, "pipeline_version": challenger_pipeline_version},
        }
        asset_snapshot = {
            "schema_version": "tenant-replay-comparison-assets-v1",
            "tenant_id": tenant_id,
            "champion": resolver.public_snapshot(champion_assets),
            "challenger": resolver.public_snapshot(challenger_assets),
        }
        asset_snapshot["resolution_hash"] = content_hash({
            "tenant_id": tenant_id,
            "champion": champion_assets["resolution_hash"],
            "challenger": challenger_assets["resolution_hash"],
        })
        assets_hash = content_hash(asset_snapshot)
        gate = self._gate(metrics, config["thresholds"], evidence_level)
        evidence_payload = {
            "tenant_id": tenant_id,
            "dataset_snapshot_id": snapshot.id, "dataset_snapshot_hash": snapshot.content_hash,
            **pinned, "segment_field": payload["segment_field"], "evidence_level": evidence_level,
            "config": config, "metrics": metrics, "details": details, "gate": gate,
            "assets": asset_snapshot, "assets_hash": assets_hash,
        }
        challenger_config_hash = content_hash(challenger_change.config_json) if challenger_change else None
        if challenger_change:
            evidence_payload.update({
                "challenger_change_id": challenger_change.id,
                "challenger_config_hash": challenger_config_hash,
            })
        evidence_hash = content_hash(evidence_payload)
        record = RuleCenterReplayComparisonRun(
            id=str(uuid4()), tenant_id=tenant_id,
            dataset_snapshot_id=snapshot.id, dataset_snapshot_hash=snapshot.content_hash,
            champion_model_key=payload["champion_model_key"], champion_model_version=str(champion_config["version"]),
            challenger_model_key=payload["challenger_model_key"], challenger_model_version=str(challenger_config["version"]),
            challenger_change_id=challenger_change.id if challenger_change else None,
            challenger_config_hash=challenger_config_hash,
            champion_pipeline_code=champion_code, champion_pipeline_version=champion_pipeline_version,
            challenger_pipeline_code=challenger_code, challenger_pipeline_version=challenger_pipeline_version,
            segment_field=payload["segment_field"], evidence_level=evidence_level,
            config_json=config, metrics_json=metrics, details_json=details, gate_json=gate,
            asset_snapshot_json=asset_snapshot, assets_hash=assets_hash,
            evidence_hash=evidence_hash, created_by=actor_subject, created_by_name=actor_name,
        )
        self.session.add(record)
        self.session.flush()
        self.audit.append(
            "rule_center_replay_comparison", record.id, "rule_center_replay_comparison_completed",
            actor_name, {"tenant_id": tenant_id, "snapshot_id": snapshot.id, "challenger_change_id": challenger_change.id if challenger_change else None, "evidence_level": evidence_level, "gate_passed": gate["passed"], "evidence_hash": evidence_hash},
        )
        self.session.commit()
        self.session.refresh(record)
        return self._to_dict(record)

    def request_exception(self, tenant_id: str, comparison_run_id: str, payload: dict,
                          actor_subject: str, actor_name: str) -> dict:
        record = self._verified_comparison(tenant_id, comparison_run_id)
        gate = record.gate_json or {}
        if gate.get("passed"):
            raise ValueError("比较门禁已通过，无需申请例外")
        today = date.today()
        valid_until = payload["valid_until"]
        if valid_until <= today:
            raise ValueError("例外有效期必须晚于今天")
        if (valid_until - today).days > 180:
            raise ValueError("例外有效期最长为 180 天")
        active = self.session.scalars(
            select(RuleCenterReplayComparisonException).where(
                RuleCenterReplayComparisonException.comparison_run_id == comparison_run_id,
                RuleCenterReplayComparisonException.tenant_id == tenant_id,
                RuleCenterReplayComparisonException.status.in_(("pending_review", "approved")),
                RuleCenterReplayComparisonException.valid_until >= today,
            )
        ).first()
        if active:
            raise ValueError("当前比较证据已有待复核或生效中的例外")
        request_hash = content_hash({
            "tenant_id": tenant_id, "comparison_run_id": record.id, "comparison_evidence_hash": record.evidence_hash,
            "reason": payload["reason"], "business_impact": payload["business_impact"],
            "compensating_controls": payload["compensating_controls"], "valid_until": valid_until,
        })
        exception = RuleCenterReplayComparisonException(
            id=str(uuid4()), tenant_id=tenant_id, comparison_run_id=record.id,
            comparison_evidence_hash=record.evidence_hash, status="pending_review",
            reason=payload["reason"], business_impact=payload["business_impact"],
            compensating_controls=payload["compensating_controls"], valid_until=valid_until,
            request_hash=request_hash, requested_by=actor_subject, requested_by_name=actor_name,
            row_version=1,
        )
        self.session.add(exception)
        self.session.flush()
        self.audit.append(
            "rule_center_replay_comparison_exception", exception.id,
            "replay_comparison_exception_requested", actor_name,
            {"tenant_id": tenant_id, "comparison_run_id": record.id, "evidence_hash": record.evidence_hash, "valid_until": valid_until.isoformat(), "request_hash": request_hash},
        )
        self.session.commit()
        self.session.refresh(exception)
        return self._exception_to_dict(exception)

    def review_exception(self, tenant_id: str, comparison_run_id: str, exception_id: str,
                         expected_row_version: int, decision: str, comment: str,
                         reviewer_subject: str, reviewer_name: str) -> dict:
        record = self._verified_comparison(tenant_id, comparison_run_id)
        exception = self.session.scalars(select(RuleCenterReplayComparisonException).where(
            RuleCenterReplayComparisonException.tenant_id == tenant_id,
            RuleCenterReplayComparisonException.id == exception_id,
        )).first()
        if exception is None or exception.comparison_run_id != comparison_run_id:
            raise LookupError("比较例外申请不存在")
        if exception.row_version != expected_row_version:
            raise ConcurrentUpdateError(f"例外申请版本已变化，当前版本为 {exception.row_version}")
        if exception.status != "pending_review":
            raise ValueError("只有待复核例外可以审批")
        if exception.requested_by == reviewer_subject:
            raise PermissionError("例外申请人与复核人必须分离")
        if exception.comparison_evidence_hash != record.evidence_hash:
            raise ValueError("比较证据已变化，例外申请失效")
        if exception.valid_until <= date.today():
            raise ValueError("例外申请已过期")
        exception.status = "approved" if decision == "approve" else "rejected"
        exception.reviewed_by = reviewer_subject
        exception.reviewed_by_name = reviewer_name
        exception.reviewed_at = datetime.now(timezone.utc)
        exception.review_comment = comment
        try:
            self.session.flush()
            self.audit.append(
                "rule_center_replay_comparison_exception", exception.id,
                f"replay_comparison_exception_{exception.status}", reviewer_name,
                {"tenant_id": tenant_id, "comparison_run_id": record.id, "decision": decision, "comment": comment, "evidence_hash": record.evidence_hash},
            )
            self.session.commit()
        except StaleDataError as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("例外申请发生并发冲突，请刷新后重试") from exc
        self.session.refresh(exception)
        return self._exception_to_dict(exception)

    def _verified_comparison(self, tenant_id: str, comparison_run_id: str) -> RuleCenterReplayComparisonRun:
        record = self._comparison(tenant_id, comparison_run_id)
        if record is None:
            raise LookupError("双模型比较运行不存在")
        if not record.gate_json:
            raise ValueError("历史比较证据未配置门禁，请使用当前阈值重新运行")
        if self.comparison_evidence_hash(record) != record.evidence_hash:
            raise ValueError("双模型比较证据哈希不一致")
        snapshot = self.session.scalars(select(RuleCenterReplayDatasetSnapshot).where(
            RuleCenterReplayDatasetSnapshot.tenant_id == tenant_id,
            RuleCenterReplayDatasetSnapshot.id == record.dataset_snapshot_id,
        )).first()
        if snapshot is None or snapshot.content_hash != record.dataset_snapshot_hash:
            raise ValueError("比较运行引用的快照已变化")
        if RuleCenterReplayDatasetRepository.snapshot_content_hash(snapshot) != snapshot.content_hash:
            raise ValueError("历史回放数据集快照哈希不一致")
        if content_hash(record.asset_snapshot_json or {}) != record.assets_hash:
            raise ValueError("双模型比较资产快照哈希不一致")
        return record

    @staticmethod
    def comparison_evidence_hash(record: RuleCenterReplayComparisonRun) -> str:
        payload = {
            "tenant_id": record.tenant_id,
            "dataset_snapshot_id": record.dataset_snapshot_id,
            "dataset_snapshot_hash": record.dataset_snapshot_hash,
            "champion": {"model_key": record.champion_model_key, "model_version": record.champion_model_version, "pipeline_code": record.champion_pipeline_code, "pipeline_version": record.champion_pipeline_version},
            "challenger": {"model_key": record.challenger_model_key, "model_version": record.challenger_model_version, "pipeline_code": record.challenger_pipeline_code, "pipeline_version": record.challenger_pipeline_version},
            "segment_field": record.segment_field, "evidence_level": record.evidence_level,
            "config": record.config_json, "metrics": record.metrics_json,
            "details": record.details_json, "gate": record.gate_json,
            "assets": record.asset_snapshot_json,
            "assets_hash": record.assets_hash,
        }
        if record.challenger_change_id:
            payload.update({
                "challenger_change_id": record.challenger_change_id,
                "challenger_config_hash": record.challenger_config_hash,
            })
        return content_hash(payload)

    @staticmethod
    def _resolve_side_assets(
        resolver,
        tenant_id: str,
        model_key: str,
        model_config: dict,
        model_version: str,
        pipeline_code: str | None,
        *,
        allow_historical: bool = False,
    ) -> dict:
        from backend.tenant_asset_repository import TenantAssetError

        try:
            if pipeline_code:
                return resolver.resolve_graph(
                    tenant_id,
                    model_key,
                    model_version=model_version if allow_historical else None,
                    pipeline_code=pipeline_code,
                    allow_historical=allow_historical,
                )
            return resolver.resolve_rating(
                tenant_id,
                model_key,
                model_version=model_version if allow_historical else None,
                allow_historical=allow_historical,
            )
        except (AttributeError, TenantAssetError) as exc:
            if isinstance(exc, TenantAssetError) and exc.code not in {
                "ASSET_NOT_FOUND", "ASSET_VERSION_NOT_FOUND"
            }:
                raise
            return resolver.resolve_config_graph(
                tenant_id,
                model_key,
                model_config,
                model_version,
                source_scope="governance_resolved_config",
                asset_id=f"governance:{model_key}:{model_version}",
                pipeline_code=pipeline_code,
                allow_historical=allow_historical,
            )

    @staticmethod
    def _asset_pipeline_pin(assets: dict) -> tuple[str, str | None]:
        pipeline = assets.get("pipeline")
        if pipeline is None:
            return "LEGACY-SCORECARD", None
        return str(pipeline["code"]), str(pipeline["version"])

    def _pin_pipeline(self, config: dict, override: str | None) -> tuple[str, int | None]:
        code = str(override or config.get("decision_pipeline_code") or "").strip().upper()
        if not code or code == "LEGACY-SCORECARD":
            return "LEGACY-SCORECARD", None
        pipeline = self.session.scalars(
            select(DecisionPipelineDefinition).where(
                DecisionPipelineDefinition.code == code,
                DecisionPipelineDefinition.is_active.is_(True),
            ).order_by(DecisionPipelineDefinition.version.desc())
        ).first()
        if pipeline is None:
            raise LookupError(f"决策管线不存在或未发布：{code}")
        return code, pipeline.version

    @staticmethod
    def _score_scale(config: dict) -> dict:
        binding_scale = (
            (config.get("scorecard_binding") or {}).get("config") or {}
        ).get("score_scale")
        configured = binding_scale or config.get("score_scale") or {}
        minimum = configured.get("min", 0)
        maximum = configured.get("max", 100)
        try:
            minimum = float(minimum)
            maximum = float(maximum)
        except (TypeError, ValueError):
            minimum, maximum = 0.0, 100.0
        if maximum <= minimum:
            minimum, maximum = 0.0, 100.0
        return {
            "min": minimum,
            "max": maximum,
            "higher_is_better": bool(configured.get("higher_is_better", True)),
            "standard_min": 0,
            "standard_max": 100,
        }

    @staticmethod
    def _standardize_score(score: float, scale: dict) -> float:
        value = (score - scale["min"]) / (scale["max"] - scale["min"]) * 100
        value = max(0.0, min(100.0, value))
        if not scale["higher_is_better"]:
            value = 100 - value
        return round(value, 6)

    @classmethod
    def _result_summary(cls, result: dict | None, scale: dict) -> dict:
        result = result or {}
        score = result.get("total_score")
        numeric_score = round(float(score), 6) if isinstance(score, (int, float)) else None
        execution = result.get("scorecard_execution") or {}
        explicit_standard = execution.get("normalized_score")
        standard_score = (
            round(float(explicit_standard), 6)
            if isinstance(explicit_standard, (int, float))
            else cls._standardize_score(numeric_score, scale) if numeric_score is not None else None
        )
        scaled_score = execution.get("scaled_score")
        bins = [
            {key: item[key] for key in ("indicator_code", "indicator_version", "indicator_name", "bin_label", "score", "weight")}
            for item in execution.get("details", [])
        ]
        return {
            "ok": bool(result.get("ok")),
            "score": numeric_score,
            "standard_score": standard_score,
            "business_score": round(float(scaled_score), 6) if isinstance(scaled_score, (int, float)) else numeric_score,
            "rating": str(result.get("rating") or "N/A"),
            "admission": str(result.get("access_strategy") or "error"),
            "suggested_limit": result.get("suggested_limit"),
            "suggested_term_days": result.get("suggested_payment_term_days"),
            "scorecard_bins": bins,
            "error": None if result.get("ok") else str(result.get("error") or "执行失败"),
        }

    @classmethod
    def _metrics(cls, details: list[dict], failures: dict, payload: dict, evidence_level: str) -> dict:
        count = len(details)
        champion = cls._side_metrics(details, "champion", failures["champion"])
        challenger = cls._side_metrics(details, "challenger", failures["challenger"])
        paired = [row for row in details if row["champion"]["standard_score"] is not None and row["challenger"]["standard_score"] is not None]
        deltas = [row["challenger"]["standard_score"] - row["champion"]["standard_score"] for row in paired]
        metrics = {
            "sample_count": count,
            "labeled_sample_count": sum(row["label"] not in (None, "") for row in details),
            "champion": champion, "challenger": challenger,
            "average_score_delta": round(sum(deltas) / len(deltas), 6) if deltas else None,
            "rating_change_rate": round(sum(row["champion"]["rating"] != row["challenger"]["rating"] for row in details) / count, 6),
            "admission_change_rate": round(sum(row["champion"]["admission"] != row["challenger"]["admission"] for row in details) / count, 6),
            "psi": cls._psi(champion["score_distribution"], challenger["score_distribution"], count),
            "segments": cls._segments(details), "warning": None,
        }
        if evidence_level == "labeled":
            labeled = [row for row in details if row["label"] not in (None, "")]
            positives = {str(value) for value in payload["positive_labels"]}
            predicted = {str(value) for value in payload["positive_admissions"]}
            for side in ("champion", "challenger"):
                metrics[side]["ks"] = cls._ks(labeled, side, positives)
                metrics[side]["confusion_matrix"] = cls._confusion(labeled, side, positives, predicted)
        else:
            metrics["warning"] = "快照不含有效标签，本次仅提供非监督稳定性证据；KS 与混淆矩阵不可计算。"
            for side in ("champion", "challenger"):
                metrics[side]["ks"] = None
                metrics[side]["confusion_matrix"] = None
        return metrics

    @classmethod
    def _side_metrics(cls, details: list[dict], side: str, failures: int) -> dict:
        scores = sorted(row[side]["standard_score"] for row in details if row[side]["standard_score"] is not None)
        raw_scores = sorted(row[side]["score"] for row in details if row[side]["score"] is not None)
        business_scores = sorted(row[side]["business_score"] for row in details if row[side]["business_score"] is not None)
        ratings: dict[str, int] = {}
        admissions: dict[str, int] = {}
        bins = {f"{low}-{low + 10}": 0 for low in cls._score_bins[:-1]}
        for row in details:
            ratings[row[side]["rating"]] = ratings.get(row[side]["rating"], 0) + 1
            admissions[row[side]["admission"]] = admissions.get(row[side]["admission"], 0) + 1
            score = row[side]["standard_score"]
            if score is not None:
                low = min(max(int(score // 10) * 10, 0), 90)
                bins[f"{low}-{low + 10}"] += 1
        middle = len(scores) // 2
        median = ((scores[middle - 1] + scores[middle]) / 2 if len(scores) % 2 == 0 else scores[middle]) if scores else None
        return {
            "failure_count": failures, "failure_rate": round(failures / len(details), 6),
            "score_mean": round(sum(scores) / len(scores), 6) if scores else None,
            "score_min": min(scores) if scores else None, "score_max": max(scores) if scores else None,
            "score_median": round(median, 6) if median is not None else None,
            "raw_score_mean": round(sum(raw_scores) / len(raw_scores), 6) if raw_scores else None,
            "raw_score_min": min(raw_scores) if raw_scores else None,
            "raw_score_max": max(raw_scores) if raw_scores else None,
            "business_score_mean": round(sum(business_scores) / len(business_scores), 6) if business_scores else None,
            "business_score_min": min(business_scores) if business_scores else None,
            "business_score_max": max(business_scores) if business_scores else None,
            "rating_distribution": ratings, "admission_distribution": admissions,
            "score_distribution": bins,
        }

    @staticmethod
    def _psi(champion: dict[str, int], challenger: dict[str, int], count: int) -> float:
        import math
        value = 0.0
        for key in champion:
            expected = max(champion[key] / count, 1e-6)
            actual = max(challenger[key] / count, 1e-6)
            value += (actual - expected) * math.log(actual / expected)
        return round(value, 6)

    @staticmethod
    def _ks(rows: list[dict], side: str, positives: set[str]) -> float | None:
        usable = [row for row in rows if row[side]["standard_score"] is not None]
        bad = sum(str(row["label"]) in positives for row in usable)
        good = len(usable) - bad
        if not good or not bad:
            return None
        cumulative_good = cumulative_bad = maximum = 0.0
        for row in sorted(usable, key=lambda item: item[side]["standard_score"]):
            if str(row["label"]) in positives:
                cumulative_bad += 1 / bad
            else:
                cumulative_good += 1 / good
            maximum = max(maximum, abs(cumulative_bad - cumulative_good))
        return round(maximum, 6)

    @staticmethod
    def _confusion(rows: list[dict], side: str, positives: set[str], predicted: set[str]) -> dict:
        matrix = {"tp": 0, "fp": 0, "tn": 0, "fn": 0}
        for row in rows:
            actual = str(row["label"]) in positives
            prediction = row[side]["admission"] in predicted
            matrix["tp" if actual and prediction else "fn" if actual else "fp" if prediction else "tn"] += 1
        return matrix

    @staticmethod
    def _segments(details: list[dict]) -> list[dict]:
        groups: dict[str, list[dict]] = {}
        for row in details:
            groups.setdefault(row["segment"], []).append(row)
        output = []
        for segment, rows in sorted(groups.items()):
            champion_scores = [row["champion"]["standard_score"] for row in rows if row["champion"]["standard_score"] is not None]
            challenger_scores = [row["challenger"]["standard_score"] for row in rows if row["challenger"]["standard_score"] is not None]
            paired = [row for row in rows if row["champion"]["standard_score"] is not None and row["challenger"]["standard_score"] is not None]
            deltas = [row["challenger"]["standard_score"] - row["champion"]["standard_score"] for row in paired]
            output.append({
                "segment": segment, "sample_count": len(rows),
                "champion_score_mean": round(sum(champion_scores) / len(champion_scores), 6) if champion_scores else None,
                "challenger_score_mean": round(sum(challenger_scores) / len(challenger_scores), 6) if challenger_scores else None,
                "average_score_delta": round(sum(deltas) / len(deltas), 6) if deltas else None,
                "rating_change_rate": round(sum(row["champion"]["rating"] != row["challenger"]["rating"] for row in rows) / len(rows), 6),
                "admission_change_rate": round(sum(row["champion"]["admission"] != row["challenger"]["admission"] for row in rows) / len(rows), 6),
            })
        return output

    @staticmethod
    def _gate(metrics: dict, thresholds: dict, evidence_level: str) -> dict:
        violations: list[dict] = []
        warnings: list[str] = []

        def maximum(key: str, label: str, actual: float | None, threshold: float) -> None:
            if actual is not None and actual > threshold:
                violations.append({
                    "key": key, "label": label, "actual": round(actual, 6),
                    "threshold": threshold, "direction": "maximum",
                    "message": f"{label} {actual:.4f} 超过上限 {threshold:.4f}",
                })

        maximum("psi", "评分分布 PSI", metrics.get("psi"), thresholds["max_psi"])
        maximum("rating_change_rate", "评级变化率", metrics.get("rating_change_rate"), thresholds["max_rating_change_rate"])
        maximum("admission_change_rate", "准入变化率", metrics.get("admission_change_rate"), thresholds["max_admission_change_rate"])
        average_delta = metrics.get("average_score_delta")
        maximum("absolute_average_score_delta", "平均分绝对差", abs(average_delta) if average_delta is not None else None, thresholds["max_absolute_average_score_delta"])
        segment_deltas = [
            abs(item["average_score_delta"])
            for item in metrics.get("segments", [])
            if item.get("average_score_delta") is not None
        ]
        maximum("max_segment_absolute_score_delta", "最大分群平均分绝对差", max(segment_deltas) if segment_deltas else None, thresholds["max_segment_absolute_score_delta"])
        champion_ks = metrics.get("champion", {}).get("ks")
        challenger_ks = metrics.get("challenger", {}).get("ks")
        if champion_ks is not None and challenger_ks is not None:
            maximum("ks_drop", "Challenger KS 下降", champion_ks - challenger_ks, thresholds["max_ks_drop"])
        elif evidence_level == "unlabeled":
            message = "快照无有效标签，不能验证 Challenger 的监督区分度"
            if thresholds["require_labeled_evidence"]:
                violations.append({
                    "key": "labeled_evidence", "label": "有标签验证证据",
                    "actual": 0, "threshold": 1, "direction": "required", "message": message,
                })
            else:
                warnings.append(message)
        return {
            "passed": not violations,
            "summary": "比较门禁通过" if not violations else f"比较门禁阻断：{len(violations)} 项超出阈值",
            "violations": violations, "warnings": warnings,
        }

    def _to_dict(self, record: RuleCenterReplayComparisonRun) -> dict:
        latest_exception = self.session.scalars(
            select(RuleCenterReplayComparisonException).where(
                RuleCenterReplayComparisonException.tenant_id == record.tenant_id,
                RuleCenterReplayComparisonException.comparison_run_id == record.id,
            ).order_by(
                RuleCenterReplayComparisonException.created_at.desc(),
                RuleCenterReplayComparisonException.id.desc(),
            )
        ).first()
        gate = deepcopy(record.gate_json) if record.gate_json else {
            "passed": False,
            "summary": "历史比较证据未配置门禁，请使用当前阈值重新运行",
            "violations": [],
            "warnings": ["该证据生成于比较门禁上线前，不能据此申请例外或作为上线门禁结论。"],
        }
        gate_passed = bool(gate.get("passed"))
        exception_effective = bool(
            latest_exception and latest_exception.status == "approved"
            and latest_exception.valid_until >= date.today()
            and latest_exception.comparison_evidence_hash == record.evidence_hash
        )
        effective_status = "passed" if gate_passed else "exception_approved" if exception_effective else "exception_pending" if latest_exception and latest_exception.status == "pending_review" else "blocked"
        return {
            "id": record.id, "tenant_id": record.tenant_id,
            "dataset_snapshot_id": record.dataset_snapshot_id,
            "dataset_snapshot_hash": record.dataset_snapshot_hash,
            "champion_model_key": record.champion_model_key, "champion_model_version": record.champion_model_version,
            "challenger_model_key": record.challenger_model_key, "challenger_model_version": record.challenger_model_version,
            "challenger_change_id": record.challenger_change_id,
            "challenger_config_hash": record.challenger_config_hash,
            "champion_pipeline_code": record.champion_pipeline_code, "champion_pipeline_version": record.champion_pipeline_version,
            "challenger_pipeline_code": record.challenger_pipeline_code, "challenger_pipeline_version": record.challenger_pipeline_version,
            "segment_field": record.segment_field, "evidence_level": record.evidence_level,
            "config": deepcopy(record.config_json), "metrics": deepcopy(record.metrics_json),
            "gate": gate, "effective_status": effective_status,
            "latest_exception": self._exception_to_dict(latest_exception) if latest_exception else None,
            "details": deepcopy(record.details_json), "evidence_hash": record.evidence_hash,
            "asset_snapshot": deepcopy(record.asset_snapshot_json), "assets_hash": record.assets_hash,
            "created_by": record.created_by, "created_by_name": record.created_by_name,
            "created_at": record.created_at.isoformat() if record.created_at else None,
        }

    @staticmethod
    def _exception_to_dict(record: RuleCenterReplayComparisonException) -> dict:
        return {
            "id": record.id, "tenant_id": record.tenant_id,
            "comparison_run_id": record.comparison_run_id,
            "comparison_evidence_hash": record.comparison_evidence_hash,
            "status": record.status, "reason": record.reason,
            "business_impact": record.business_impact,
            "compensating_controls": record.compensating_controls,
            "valid_until": record.valid_until.isoformat(), "request_hash": record.request_hash,
            "requested_by": record.requested_by, "requested_by_name": record.requested_by_name,
            "reviewed_by": record.reviewed_by, "reviewed_by_name": record.reviewed_by_name,
            "reviewed_at": record.reviewed_at.isoformat() if record.reviewed_at else None,
            "review_comment": record.review_comment, "row_version": record.row_version,
            "created_at": record.created_at.isoformat() if record.created_at else None,
            "updated_at": record.updated_at.isoformat() if record.updated_at else None,
        }

    def _comparison(self, tenant_id: str, comparison_run_id: str) -> RuleCenterReplayComparisonRun | None:
        return self.session.scalars(select(RuleCenterReplayComparisonRun).where(
            RuleCenterReplayComparisonRun.tenant_id == tenant_id,
            RuleCenterReplayComparisonRun.id == comparison_run_id,
        )).first()


class RuleCenterReleasePackageRepository:
    """Validate and atomically publish dependency-linked rule-center candidates."""

    _asset_order = {"rule": 1, "rule_set": 2, "pipeline": 3}
    _models = {
        "rule": RuleDefinition,
        "rule_set": RuleSetDefinition,
        "pipeline": DecisionPipelineDefinition,
    }

    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def list_packages(self) -> list[dict]:
        rows = self.session.scalars(
            select(RuleCenterReleasePackage).order_by(
                RuleCenterReleasePackage.created_at.desc(),
                RuleCenterReleasePackage.id.desc(),
            )
        ).all()
        return [self._package_to_dict(row) for row in rows]

    def list_replays(self, tenant_id: str, package_id: str) -> list[dict]:
        if self.session.get(RuleCenterReleasePackage, package_id) is None:
            raise LookupError("规则中心发布包不存在")
        rows = self.session.scalars(
            select(RuleCenterReplayRun)
            .where(
                RuleCenterReplayRun.tenant_id == tenant_id,
                RuleCenterReplayRun.package_id == package_id,
            )
            .order_by(RuleCenterReplayRun.created_at.desc(), RuleCenterReplayRun.id.desc())
        ).all()
        return [self._replay_to_dict(row) for row in rows]

    def run_replay(
        self,
        tenant_id: str,
        package_id: str,
        dataset_snapshot_id: str,
        model_key: str,
        model_config: dict,
        pipeline_code: str | None,
        thresholds: dict,
        actor_subject: str,
        actor_name: str,
    ) -> dict:
        from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
        from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
        from rating.decision_pipeline import run_decision_pipeline_sandbox
        from rating.scorecard import rate_counterparty

        package = self.session.get(RuleCenterReleasePackage, package_id)
        if package is None:
            raise LookupError("规则中心发布包不存在")
        if package.status != "draft":
            raise ValueError("只有待提交发布包可以运行发布前回放")
        snapshot = self.session.scalars(select(RuleCenterReplayDatasetSnapshot).where(
            RuleCenterReplayDatasetSnapshot.tenant_id == tenant_id,
            RuleCenterReplayDatasetSnapshot.id == dataset_snapshot_id,
        )).first()
        if snapshot is None:
            raise LookupError("历史回放数据集快照不存在")
        actual_snapshot_hash = RuleCenterReplayDatasetRepository.snapshot_content_hash(snapshot)
        if actual_snapshot_hash != snapshot.content_hash:
            raise ValueError("历史回放数据集快照哈希不一致")
        dataset = self.session.scalars(select(RuleCenterReplayDataset).where(
            RuleCenterReplayDataset.tenant_id == tenant_id,
            RuleCenterReplayDataset.id == snapshot.dataset_id,
        )).first()
        if dataset is None or dataset.status != "active":
            raise ValueError("历史回放数据集不可用")
        asset_repository = TenantAssetRepository(self.session)
        resolver = TenantRuntimeAssetResolver(asset_repository, DemoRepository())
        try:
            model_asset = resolver.resolve_model(tenant_id, model_key)
        except TenantAssetError as exc:
            if exc.code not in {"ASSET_NOT_FOUND", "ASSET_VERSION_NOT_FOUND"}:
                raise
            model_asset = resolver.resolve_config_graph(
                tenant_id,
                model_key,
                model_config,
                str(model_config.get("version") or "unknown"),
                source_scope="governance_resolved_config",
                asset_id=f"governance:{model_key}:{model_config.get('version') or 'unknown'}",
            )["model"]
        model_config = deepcopy(model_asset["config"])
        changes = self._package_changes(package.id, {"package_draft"})
        candidate_rules, candidate_sets, candidate_pipelines = self._definition_maps(changes)
        affected_codes = self._affected_pipeline_codes(
            changes, candidate_sets, candidate_pipelines
        )
        selected_code = pipeline_code or (affected_codes[0] if len(affected_codes) == 1 else None)
        if not selected_code:
            raise ValueError("发布包影响多条管线，请明确选择回放管线")
        if selected_code not in affected_codes:
            raise ValueError("所选管线不在发布包影响范围内")
        candidate_pipeline = candidate_pipelines.get(selected_code)
        if candidate_pipeline is None:
            raise ValueError("所选候选管线不存在")

        active_rules, active_sets, active_pipelines = self._definition_maps([])
        baseline_pipeline = active_pipelines.get(selected_code)
        try:
            baseline_assets = resolver.resolve_graph(
                tenant_id, model_key, pipeline_code=selected_code
            )
        except TenantAssetError as exc:
            if exc.code not in {"ASSET_NOT_FOUND", "ASSET_VERSION_NOT_FOUND"}:
                raise
            baseline_assets = None

        change_map = {(item.entity_type, item.template_key): item for item in changes}

        def post_release_asset(asset_type: str, code: str, fallback: dict) -> dict:
            current = None
            try:
                current = asset_repository.resolve(tenant_id, asset_type, code)
            except TenantAssetError as exc:
                if exc.code not in {"ASSET_NOT_FOUND", "ASSET_VERSION_NOT_FOUND"}:
                    raise
            change = change_map.get((asset_type, code))
            tenant_keeps_current = current and current["source_scope"] in {
                "tenant_override", "platform_pinned"
            }
            if current and (change is None or tenant_keeps_current):
                definition = deepcopy(current["config"])
                return TenantRuntimeAssetResolver.runtime_asset(current, definition)
            if change is not None:
                definition = deepcopy(change.config_json)
                config_hash = content_hash(definition)
                item = {
                    "asset_type": asset_type,
                    "code": code,
                    "version": str(change.candidate_version),
                    "config_hash": config_hash,
                    "source_scope": "governance_candidate",
                    "asset_id": change.id,
                    "binding_id": current.get("binding_id") if current else None,
                    "override_id": None,
                    "config": definition,
                    "definition": definition,
                }
                item["resolution_hash"] = content_hash({
                    "tenant_id": tenant_id,
                    "asset_type": asset_type,
                    "code": code,
                    "version": item["version"],
                    "config_hash": config_hash,
                    "source_scope": item["source_scope"],
                    "asset_id": item["asset_id"],
                })
                return item
            raise LookupError(f"发布包候选依赖不存在：{asset_type}:{code}")

        candidate_pipeline_asset = post_release_asset(
            "pipeline", selected_code, candidate_pipeline
        )
        candidate_pipeline = deepcopy(candidate_pipeline_asset["definition"])
        candidate_rule_set_assets: list[dict] = []
        candidate_rule_assets: list[dict] = []
        for stage in candidate_pipeline.get("stages_json") or []:
            set_code = str(stage.get("rule_set_code") or "").strip().upper()
            if not set_code:
                continue
            set_asset = post_release_asset(
                "rule_set", set_code, candidate_sets.get(set_code) or {}
            )
            candidate_sets[set_code] = deepcopy(set_asset["definition"])
            candidate_rule_set_assets.append(set_asset)
            for rule_code in set_asset["definition"].get("rule_codes") or []:
                normalized_rule_code = str(rule_code).strip().upper()
                rule_asset = post_release_asset(
                    "rule", normalized_rule_code,
                    candidate_rules.get(normalized_rule_code) or {},
                )
                candidate_rules[normalized_rule_code] = deepcopy(rule_asset["definition"])
                candidate_rule_assets.append(rule_asset)

        candidate_rule_set_assets = list({item["code"]: item for item in candidate_rule_set_assets}.values())
        candidate_rule_assets = list({item["code"]: item for item in candidate_rule_assets}.values())
        candidate_assets = {
            "model": model_asset,
            "scorecard": deepcopy(model_asset.get("scorecard")),
            "pipeline": candidate_pipeline_asset,
            "rule_sets": candidate_rule_set_assets,
            "rules": candidate_rule_assets,
            "indicators": resolver.resolve_screening_indicators(tenant_id, model_config, candidate_pipeline),
            "screening_snapshot_version": "tenant-screening-indicators-v1",
        }
        candidate_assets["screening_snapshot_hash"] = content_hash(candidate_assets["indicators"])
        candidate_assets["resolution_hash"] = content_hash({
            "model": model_asset["resolution_hash"],
            "scorecard": (model_asset.get("scorecard") or {}).get("resolution_hash"),
            "pipeline": candidate_pipeline_asset["resolution_hash"],
            "rule_sets": [item["resolution_hash"] for item in candidate_rule_set_assets],
            "rules": [item["resolution_hash"] for item in candidate_rule_assets],
            "indicators": [item["resolution_hash"] for item in candidate_assets["indicators"]],
            "screening_weights": [{"code": item["code"], "weight": item["effective_weight"]} for item in candidate_assets["indicators"]],
        })
        asset_snapshot = {
            "schema_version": "tenant-release-package-replay-assets-v1",
            "tenant_id": tenant_id,
            "baseline": (
                resolver.public_snapshot(baseline_assets)
                if baseline_assets
                else {
                    "model": resolver.public_asset(model_asset),
                    "scorecard": resolver.public_asset(model_asset.get("scorecard")),
                    "pipeline": None,
                    "rule_sets": [],
                    "rules": [],
                    "resolution_hash": None,
                    "degraded_reason": "no_active_baseline_pipeline",
                }
            ),
            "candidate": resolver.public_snapshot(candidate_assets),
            "package_config_hash": package.config_hash,
        }
        asset_snapshot["resolution_hash"] = content_hash({
            "tenant_id": tenant_id,
            "baseline": (baseline_assets or {}).get("resolution_hash"),
            "candidate": candidate_assets["resolution_hash"],
            "package_config_hash": package.config_hash,
        })
        assets_hash = content_hash(asset_snapshot)
        selected_entries = deepcopy((snapshot.samples_json or [])[: int(thresholds["sample_limit"])])
        if not selected_entries:
            raise ValueError("回放样本不能为空")

        details = []
        baseline_hits: dict[str, int] = {}
        candidate_hits: dict[str, int] = {}
        rating_matrix = self._empty_matrix(["AAA", "AA", "A", "BBB", "BB", "B", "C", "D", "N/A"])
        admission_labels = ["approve", "manual_review", "reject", "error"]
        admission_matrix = self._empty_matrix(admission_labels)
        failures = rating_changes = decision_changes = tightened = loosened = 0
        score_deltas: list[float] = []

        for entry in selected_entries:
            sample = deepcopy(entry.get("sample") or {})
            baseline_context = {"counterparty": deepcopy(sample), "config": deepcopy(model_config)}
            if baseline_assets:
                baseline = resolver.execute_rating(deepcopy(sample), baseline_assets)
            elif baseline_pipeline:
                baseline = run_decision_pipeline_sandbox(
                    baseline_pipeline, active_sets, active_rules, baseline_context
                )
            else:
                baseline_config = deepcopy(model_config)
                baseline_config["decision_pipeline_code"] = ""
                baseline = rate_counterparty(deepcopy(sample), baseline_config)
            candidate_context = resolver.pipeline_context(sample, candidate_assets)
            candidate = run_decision_pipeline_sandbox(
                candidate_pipeline, candidate_sets, candidate_rules, candidate_context
            )

            baseline_ok = bool(baseline and baseline.get("ok"))
            candidate_ok = bool(candidate and candidate.get("ok"))
            if not baseline_ok or not candidate_ok:
                failures += 1
            before_rating = str((baseline or {}).get("rating") or "N/A")
            after_rating = str((candidate or {}).get("rating") or "N/A")
            if before_rating not in rating_matrix:
                before_rating = "N/A"
            if after_rating not in rating_matrix[before_rating]:
                after_rating = "N/A"
            rating_matrix[before_rating][after_rating] += 1
            rating_changes += before_rating != after_rating

            before_admission = self._admission(baseline)
            after_admission = self._admission(candidate)
            admission_matrix[before_admission][after_admission] += 1
            decision_changes += before_admission != after_admission
            before_rank = admission_labels.index(before_admission)
            after_rank = admission_labels.index(after_admission)
            tightened += after_rank > before_rank and after_admission != "error"
            loosened += after_rank < before_rank and before_admission != "error"
            if baseline_ok and candidate_ok:
                before_score = baseline.get("total_score")
                after_score = candidate.get("total_score")
                if isinstance(before_score, (int, float)) and isinstance(after_score, (int, float)):
                    score_deltas.append(float(after_score) - float(before_score))

            before_codes = self._hit_codes(baseline, baseline_context)
            after_codes = self._hit_codes(candidate, candidate_context)
            for code in before_codes:
                baseline_hits[code] = baseline_hits.get(code, 0) + 1
            for code in after_codes:
                candidate_hits[code] = candidate_hits.get(code, 0) + 1
            details.append(
                {
                    "counterparty_id": sample.get("id"),
                    "counterparty_name": sample.get("name"),
                    "sample_label": deepcopy(entry.get("label")),
                    "observed_at": entry.get("observed_at"),
                    "baseline": self._decision_summary(baseline, before_admission, before_codes),
                    "candidate": self._decision_summary(candidate, after_admission, after_codes),
                    "changed": before_rating != after_rating or before_admission != after_admission,
                }
            )

        sample_count = len(selected_entries)
        failure_rate = failures / sample_count
        decision_change_rate = decision_changes / sample_count
        errors = []
        if sample_count < int(thresholds["min_sample_count"]):
            errors.append(f"有效样本 {sample_count} 少于门禁要求 {thresholds['min_sample_count']}")
        if failure_rate > float(thresholds["max_execution_failure_rate"]):
            errors.append(f"执行失败率 {failure_rate:.1%} 超过阈值 {float(thresholds['max_execution_failure_rate']):.1%}")
        if decision_change_rate > float(thresholds["max_decision_change_rate"]):
            errors.append(f"准入变化率 {decision_change_rate:.1%} 超过阈值 {float(thresholds['max_decision_change_rate']):.1%}")
        warnings = [] if sample_count >= 30 else ["当前为小样本开发验证证据，不能替代正式生产回溯"]
        metrics = {
            "sample_count": sample_count,
            "failure_count": failures,
            "failure_rate": round(failure_rate, 6),
            "rating_change_count": rating_changes,
            "rating_change_rate": round(rating_changes / sample_count, 6),
            "decision_change_count": decision_changes,
            "decision_change_rate": round(decision_change_rate, 6),
            "tightened_count": tightened,
            "loosened_count": loosened,
            "average_score_delta": round(sum(score_deltas) / len(score_deltas), 4) if score_deltas else None,
            "baseline_rule_hits": self._hit_rates(baseline_hits, sample_count),
            "candidate_rule_hits": self._hit_rates(candidate_hits, sample_count),
            "rating_migration_matrix": rating_matrix,
            "admission_migration_matrix": admission_matrix,
        }
        gate = {"passed": not errors, "errors": errors, "warnings": warnings, "summary": "回放门禁通过" if not errors else "；".join(errors)}
        evidence_payload = {
            "tenant_id": tenant_id,
            "package_id": package.id,
            "package_config_hash": package.config_hash,
            "dataset_snapshot_id": snapshot.id,
            "dataset_snapshot_hash": snapshot.content_hash,
            "model_key": model_key,
            "model_version": model_asset.get("version", ""),
            "pipeline_code": selected_code,
            "sample_ids": [item.get("sample", {}).get("id") for item in selected_entries],
            "thresholds": thresholds,
            "metrics": metrics,
            "details": details,
            "gate": gate,
            "assets": asset_snapshot,
            "assets_hash": assets_hash,
        }
        record = RuleCenterReplayRun(
            id=str(uuid4()), tenant_id=tenant_id,
            package_id=package.id, package_config_hash=package.config_hash,
            dataset_snapshot_id=snapshot.id, dataset_snapshot_hash=snapshot.content_hash,
            model_key=model_key, model_version=str(model_asset.get("version", "")),
            pipeline_code=selected_code, sample_source=f"dataset:{dataset.code}:v{snapshot.version}",
            sample_count=sample_count, status="completed", thresholds_json=deepcopy(thresholds),
            metrics_json=metrics, details_json=details, gate_json=gate,
            asset_snapshot_json=asset_snapshot, assets_hash=assets_hash,
            evidence_hash=content_hash(evidence_payload), created_by=actor_subject,
            created_by_name=actor_name,
        )
        self.session.add(record)
        self.session.flush()
        self.audit.append(
            "rule_center_replay", record.id, "rule_center_replay_completed", actor_name,
            {"tenant_id": tenant_id, "package_id": package.id, "dataset_snapshot_id": snapshot.id, "dataset_snapshot_hash": snapshot.content_hash, "pipeline_code": selected_code, "sample_count": sample_count, "gate": gate, "evidence_hash": record.evidence_hash},
        )
        self.session.commit()
        self.session.refresh(record)
        return self._replay_to_dict(record)

    def preview(self, change_ids: list[str]) -> dict:
        changes = self._changes(change_ids, {"draft"})
        return self._analyze(changes)

    def create(
        self,
        name: str,
        change_reason: str,
        change_ids: list[str],
        actor_subject: str,
        actor_name: str,
        allow_admin: bool = False,
    ) -> dict:
        changes = self._changes(change_ids, {"draft"})
        if not allow_admin and any(row.created_by != actor_subject for row in changes):
            raise PermissionError("发布包只能包含当前用户创建的治理草稿")
        analysis = self._analyze(changes)
        if not analysis["release_gate"]["passed"]:
            raise ValueError(analysis["release_gate"]["summary"])
        package = RuleCenterReleasePackage(
            id=str(uuid4()),
            name=name,
            change_reason=change_reason,
            status="draft",
            config_hash=analysis["config_hash"],
            dependency_snapshot_json=deepcopy(analysis["dependency_snapshot"]),
            impact_json=deepcopy(analysis["impact"]),
            created_by=actor_subject,
            created_by_name=actor_name,
        )
        self.session.add(package)
        for sequence, row in enumerate(self._ordered(changes), start=1):
            row.status = "package_draft"
            self.session.add(
                RuleCenterReleasePackageMember(
                    id=str(uuid4()),
                    package_id=package.id,
                    change_id=row.id,
                    asset_type=row.entity_type,
                    code=row.template_key,
                    candidate_version=row.candidate_version,
                    sequence=sequence,
                )
            )
        return self._commit_package(
            package,
            "rule_center_package_created",
            actor_name,
            {"config_hash": package.config_hash, "member_count": len(changes)},
        )

    def submit(
        self,
        tenant_id: str,
        package_id: str,
        expected_row_version: int,
        actor_subject: str,
        actor_name: str,
        allow_admin: bool = False,
    ) -> dict:
        package = self._versioned_package(package_id, expected_row_version)
        if package.status != "draft":
            raise ValueError("只有草稿发布包可以提交复核")
        if package.created_by != actor_subject and not allow_admin:
            raise PermissionError("只有发布包创建人可以提交复核")
        changes = self._package_changes(package.id, {"package_draft"})
        analysis = self._analyze(changes)
        if not analysis["release_gate"]["passed"]:
            raise ValueError(analysis["release_gate"]["summary"])
        package.config_hash = analysis["config_hash"]
        package.dependency_snapshot_json = deepcopy(analysis["dependency_snapshot"])
        package.impact_json = deepcopy(analysis["impact"])
        self._assert_replay_gate(tenant_id, package, changes)
        package.status = "pending_review"
        package.submitted_at = datetime.now(timezone.utc)
        for row in changes:
            row.status = "package_pending_review"
        return self._commit_package(
            package,
            "rule_center_package_submitted",
            actor_name,
            {"config_hash": package.config_hash, "member_count": len(changes)},
        )

    def review(
        self,
        tenant_id: str,
        package_id: str,
        expected_row_version: int,
        decision: str,
        comment: str,
        reviewer_subject: str,
        reviewer_name: str,
    ) -> dict:
        package = self._versioned_package(package_id, expected_row_version)
        if package.status != "pending_review":
            raise ValueError("只有待复核发布包可以执行评审")
        if package.created_by == reviewer_subject:
            raise PermissionError("发布包创建人与复核人必须分离")
        changes = self._package_changes(package.id, {"package_pending_review"})
        now = datetime.now(timezone.utc)
        package.reviewed_by = reviewer_subject
        package.reviewed_by_name = reviewer_name
        package.reviewed_at = now
        package.review_comment = comment
        if decision == "reject":
            package.status = "rejected"
            for row in changes:
                row.status = "draft"
            return self._commit_package(
                package,
                "rule_center_package_rejected",
                reviewer_name,
                {"comment": comment},
            )

        analysis = self._analyze(changes)
        if not analysis["release_gate"]["passed"]:
            raise ConcurrentUpdateError(analysis["release_gate"]["summary"])
        if analysis["config_hash"] != package.config_hash:
            raise ConcurrentUpdateError("发布包成员配置已变化，请重新创建发布包")
        if analysis["dependency_snapshot"] != package.dependency_snapshot_json:
            raise ConcurrentUpdateError("发布包依赖环境已变化，请重新分析后提交")
        self._assert_replay_gate(tenant_id, package, changes, concurrent=True)
        try:
            for row in self._ordered(changes):
                repository = self._repository(row.entity_type)
                repository._publish(
                    deepcopy(row.config_json),
                    reviewer_subject,
                    reviewer_name,
                    row,
                    commit=False,
                )
            package.status = "published"
            package.published_at = now
            self.audit.append(
                "rule_center_release_package",
                package.id,
                "rule_center_package_published",
                reviewer_name,
                {
                    "config_hash": package.config_hash,
                    "member_count": len(changes),
                    "members": [
                        {
                            "asset_type": row.entity_type,
                            "code": row.template_key,
                            "version": row.candidate_version,
                        }
                        for row in self._ordered(changes)
                    ],
                    "comment": comment,
                },
            )
            self.session.commit()
        except (IntegrityError, StaleDataError, ValueError, ConcurrentUpdateError) as exc:
            self.session.rollback()
            if isinstance(exc, ConcurrentUpdateError):
                raise
            raise ConcurrentUpdateError("发布包原子发布失败，所有成员均已回滚") from exc
        self.session.refresh(package)
        return self._package_to_dict(package)

    def _analyze(self, changes: list[ModelChangeRecord]) -> dict:
        ordered = self._ordered(changes)
        candidate_by_asset = {
            (row.entity_type, row.template_key): row for row in ordered
        }
        errors: list[str] = []
        dependencies: list[dict] = []
        base_versions: dict[str, str] = {}
        member_rows = []
        changed_rules = set()
        changed_sets = set()

        for row in ordered:
            active = self._active(row.entity_type, row.template_key)
            current_version = str(active.version if active else 0)
            actual_config_hash = content_hash(row.config_json)
            recorded_config_hash = (row.validation_json or {}).get("config_hash")
            key = f"{row.entity_type}:{row.template_key}"
            base_versions[key] = current_version
            if current_version != row.base_version:
                errors.append(
                    f"{row.template_key} 生效基线已从 v{row.base_version} 变化为 v{current_version}"
                )
            if recorded_config_hash != actual_config_hash:
                errors.append(f"{row.template_key} 候选配置指纹不一致")
            member_rows.append(
                {
                    "change_id": row.id,
                    "asset_type": row.entity_type,
                    "code": row.template_key,
                    "base_version": row.base_version,
                    "candidate_version": row.candidate_version,
                    "config_hash": actual_config_hash,
                    "change_type": "update" if active else "create",
                }
            )
            if row.entity_type == "rule":
                changed_rules.add(row.template_key)
            elif row.entity_type == "rule_set":
                changed_sets.add(row.template_key)

        for row in ordered:
            refs: list[tuple[str, str]] = []
            if row.entity_type == "rule_set":
                refs = [("rule", str(code)) for code in row.config_json.get("rule_codes", [])]
            elif row.entity_type == "pipeline":
                refs = [
                    ("rule_set", str(stage.get("rule_set_code")))
                    for stage in row.config_json.get("stages_json", [])
                    if stage.get("rule_set_code")
                ]
            for dependency_type, code in refs:
                candidate = candidate_by_asset.get((dependency_type, code))
                active = self._active(dependency_type, code)
                if candidate:
                    source = "package"
                    version = candidate.candidate_version
                elif active:
                    source = "active"
                    version = str(active.version)
                else:
                    errors.append(f"{row.template_key} 缺少依赖 {dependency_type}:{code}")
                    source = "missing"
                    version = "0"
                dependencies.append(
                    {
                        "asset_type": row.entity_type,
                        "code": row.template_key,
                        "depends_on_type": dependency_type,
                        "depends_on_code": code,
                        "source": source,
                        "version": version,
                    }
                )

        downstream_sets = set()
        if changed_rules:
            active_sets = self.session.scalars(
                select(RuleSetDefinition).where(RuleSetDefinition.is_active.is_(True))
            ).all()
            downstream_sets = {
                item.code
                for item in active_sets
                if changed_rules.intersection(set(item.rule_codes or []))
            }
        impacted_sets = changed_sets | downstream_sets
        downstream_pipelines = set()
        if impacted_sets:
            active_pipelines = self.session.scalars(
                select(DecisionPipelineDefinition).where(
                    DecisionPipelineDefinition.is_active.is_(True)
                )
            ).all()
            downstream_pipelines = {
                item.code
                for item in active_pipelines
                if impacted_sets.intersection(
                    {
                        str(stage.get("rule_set_code"))
                        for stage in item.stages_json or []
                        if stage.get("rule_set_code")
                    }
                )
            }

        dependency_snapshot = {
            "base_versions": base_versions,
            "dependencies": sorted(
                dependencies,
                key=lambda item: (
                    item["asset_type"],
                    item["code"],
                    item["depends_on_type"],
                    item["depends_on_code"],
                ),
            ),
        }
        config_hash = content_hash(
            {
                "members": member_rows,
                "dependency_snapshot": dependency_snapshot,
            }
        )
        impact = {
            "member_count": len(member_rows),
            "create_count": sum(item["change_type"] == "create" for item in member_rows),
            "update_count": sum(item["change_type"] == "update" for item in member_rows),
            "asset_counts": {
                asset_type: sum(item["asset_type"] == asset_type for item in member_rows)
                for asset_type in self._asset_order
            },
            "package_dependency_count": sum(item["source"] == "package" for item in dependencies),
            "active_dependency_count": sum(item["source"] == "active" for item in dependencies),
            "downstream_assets": {
                "rule_sets": sorted(downstream_sets),
                "pipelines": sorted(downstream_pipelines),
            },
        }
        summary = "发布门禁通过" if not errors else "；".join(errors)
        return {
            "config_hash": config_hash,
            "members": member_rows,
            "dependency_snapshot": dependency_snapshot,
            "impact": impact,
            "release_gate": {"passed": not errors, "errors": errors, "summary": summary},
        }

    def _changes(
        self, change_ids: list[str], allowed_statuses: set[str]
    ) -> list[ModelChangeRecord]:
        unique_ids = list(dict.fromkeys(change_ids))
        if not unique_ids or len(unique_ids) != len(change_ids):
            raise ValueError("发布包成员不能为空或重复")
        rows = list(
            self.session.scalars(
                select(ModelChangeRecord).where(ModelChangeRecord.id.in_(unique_ids))
            ).all()
        )
        by_id = {row.id: row for row in rows}
        if len(rows) != len(unique_ids):
            raise LookupError("发布包包含不存在的治理变更")
        ordered = [by_id[change_id] for change_id in unique_ids]
        if any(row.entity_type not in self._asset_order for row in ordered):
            raise ValueError("发布包仅支持规则、规则集和决策管线")
        if any(row.status not in allowed_statuses for row in ordered):
            raise ValueError("发布包成员状态已变化，请刷新后重新选择")
        assets = {(row.entity_type, row.template_key) for row in ordered}
        if len(assets) != len(ordered):
            raise ValueError("同一发布包不能包含同一资产的多个候选版本")
        return ordered

    def _definition_maps(self, changes: list[ModelChangeRecord]) -> tuple[dict, dict, dict]:
        rules = {
            row.code: {
                "code": row.code, "name": row.name, "enabled": row.enabled,
                "conditions_json": deepcopy(row.conditions_json),
                "condition_relation": row.condition_relation,
                "actions_json": deepcopy(row.actions_json), "priority": row.priority,
                "version": row.version,
            }
            for row in self.session.scalars(
                select(RuleDefinition).where(RuleDefinition.is_active.is_(True))
            ).all()
        }
        rule_sets = {
            row.code: {
                "code": row.code, "rule_codes": deepcopy(row.rule_codes),
                "evaluation_strategy": row.evaluation_strategy, "version": row.version,
            }
            for row in self.session.scalars(
                select(RuleSetDefinition).where(RuleSetDefinition.is_active.is_(True))
            ).all()
        }
        pipelines = {
            row.code: {
                "code": row.code, "stages_json": deepcopy(row.stages_json),
                "version": row.version,
            }
            for row in self.session.scalars(
                select(DecisionPipelineDefinition).where(DecisionPipelineDefinition.is_active.is_(True))
            ).all()
        }
        for change in changes:
            item = deepcopy(change.config_json)
            item["version"] = change.candidate_version
            if change.entity_type == "rule":
                rules[change.template_key] = item
            elif change.entity_type == "rule_set":
                rule_sets[change.template_key] = item
            elif change.entity_type == "pipeline":
                pipelines[change.template_key] = item
        return rules, rule_sets, pipelines

    @staticmethod
    def _affected_pipeline_codes(
        changes: list[ModelChangeRecord], rule_sets: dict[str, dict], pipelines: dict[str, dict]
    ) -> list[str]:
        changed_rules = {row.template_key for row in changes if row.entity_type == "rule"}
        impacted_sets = {row.template_key for row in changes if row.entity_type == "rule_set"}
        impacted_sets.update(
            code for code, item in rule_sets.items()
            if changed_rules.intersection(set(item.get("rule_codes", [])))
        )
        impacted_pipelines = {row.template_key for row in changes if row.entity_type == "pipeline"}
        impacted_pipelines.update(
            code for code, item in pipelines.items()
            if impacted_sets.intersection({
                str(stage.get("rule_set_code")) for stage in item.get("stages_json", [])
                if stage.get("rule_set_code")
            })
        )
        return sorted(impacted_pipelines)

    def _assert_replay_gate(
        self, tenant_id: str, package: RuleCenterReleasePackage,
        changes: list[ModelChangeRecord], concurrent: bool = False
    ) -> None:
        _, rule_sets, pipelines = self._definition_maps(changes)
        if not self._affected_pipeline_codes(changes, rule_sets, pipelines):
            return
        replay = self.session.scalars(
            select(RuleCenterReplayRun)
            .where(
                RuleCenterReplayRun.tenant_id == tenant_id,
                RuleCenterReplayRun.package_id == package.id,
                RuleCenterReplayRun.package_config_hash == package.config_hash,
                RuleCenterReplayRun.status == "completed",
            )
            .order_by(RuleCenterReplayRun.created_at.desc(), RuleCenterReplayRun.id.desc())
        ).first()
        message = None
        if replay is None:
            message = "发布包必须先完成与当前配置指纹一致的历史样本回放"
        elif not replay.dataset_snapshot_id or not replay.dataset_snapshot_hash:
            message = "发布前回放必须绑定不可变历史数据集快照"
        else:
            snapshot = self.session.scalars(select(RuleCenterReplayDatasetSnapshot).where(
                RuleCenterReplayDatasetSnapshot.tenant_id == tenant_id,
                RuleCenterReplayDatasetSnapshot.id == replay.dataset_snapshot_id,
            )).first()
            if snapshot is None:
                message = "发布前回放引用的历史数据集快照不存在"
            elif snapshot.content_hash != replay.dataset_snapshot_hash:
                message = "发布前回放引用的历史数据集快照已变化"
            elif snapshot.content_hash != RuleCenterReplayDatasetRepository.snapshot_content_hash(snapshot):
                message = "历史数据集快照内容哈希不一致"
        if not message and replay.evidence_hash != self._replay_evidence_hash(replay):
            message = "发布前回放证据哈希不一致"
        elif not message and content_hash(replay.asset_snapshot_json or {}) != replay.assets_hash:
            message = "发布前回放资产快照哈希不一致"
        elif not message and not (replay.gate_json or {}).get("passed"):
            message = f"发布前回放门禁未通过：{(replay.gate_json or {}).get('summary', '')}"
        if message:
            if concurrent:
                raise ConcurrentUpdateError(message)
            raise ValueError(message)

    @staticmethod
    def _empty_matrix(labels: list[str]) -> dict[str, dict[str, int]]:
        return {before: {after: 0 for after in labels} for before in labels}

    @staticmethod
    def _admission(result: dict | None) -> str:
        if not result or not result.get("ok"):
            return "error"
        explicit = result.get("final_admission")
        if explicit in {"approve", "manual_review", "reject"}:
            return str(explicit)
        access = str(result.get("access_strategy", ""))
        if access in {"禁入", "不建议准入"}:
            return "reject"
        if result.get("review_required") or access in {"人工复核", "限制准入", "审慎准入"}:
            return "manual_review"
        return "approve"

    @staticmethod
    def _hit_codes(result: dict | None, context: dict) -> list[str]:
        codes = set()
        for item in (result or {}).get("strong_rule_hits", []) or []:
            code = (item.get("code") or item.get("id")) if isinstance(item, dict) else None
            if code:
                codes.add(str(code))
        for stage in context.get("pipeline_trace", {}).get("stages", []) or []:
            for item in stage.get("output", {}).get("triggered_rules", []) or []:
                if item.get("code"):
                    codes.add(str(item["code"]))
        return sorted(codes)

    @staticmethod
    def _decision_summary(result: dict | None, admission: str, hit_codes: list[str]) -> dict:
        return {
            "ok": bool(result and result.get("ok")),
            "score": (result or {}).get("total_score"),
            "rating": (result or {}).get("rating"),
            "access_strategy": (result or {}).get("access_strategy"),
            "admission": admission,
            "rule_hits": hit_codes,
            "error": (result or {}).get("error"),
        }

    @staticmethod
    def _hit_rates(counts: dict[str, int], sample_count: int) -> list[dict]:
        return [
            {"code": code, "hit_count": count, "hit_rate": round(count / sample_count, 6)}
            for code, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]

    @staticmethod
    def _replay_evidence_hash(record: RuleCenterReplayRun) -> str:
        return content_hash({
            "tenant_id": record.tenant_id,
            "package_id": record.package_id,
            "package_config_hash": record.package_config_hash,
            "dataset_snapshot_id": record.dataset_snapshot_id,
            "dataset_snapshot_hash": record.dataset_snapshot_hash,
            "model_key": record.model_key,
            "model_version": record.model_version,
            "pipeline_code": record.pipeline_code,
            "sample_ids": [item.get("counterparty_id") for item in record.details_json or []],
            "thresholds": record.thresholds_json,
            "metrics": record.metrics_json,
            "details": record.details_json,
            "gate": record.gate_json,
            "assets": record.asset_snapshot_json,
            "assets_hash": record.assets_hash,
        })

    @staticmethod
    def _replay_to_dict(record: RuleCenterReplayRun) -> dict:
        return {
            "id": record.id, "tenant_id": record.tenant_id,
            "package_id": record.package_id,
            "package_config_hash": record.package_config_hash,
            "dataset_snapshot_id": record.dataset_snapshot_id,
            "dataset_snapshot_hash": record.dataset_snapshot_hash,
            "model_key": record.model_key, "model_version": record.model_version,
            "pipeline_code": record.pipeline_code, "sample_source": record.sample_source,
            "sample_count": record.sample_count, "status": record.status,
            "thresholds": deepcopy(record.thresholds_json),
            "metrics": deepcopy(record.metrics_json), "details": deepcopy(record.details_json),
            "gate": deepcopy(record.gate_json), "evidence_hash": record.evidence_hash,
            "asset_snapshot": deepcopy(record.asset_snapshot_json),
            "assets_hash": record.assets_hash,
            "created_by": record.created_by, "created_by_name": record.created_by_name,
            "created_at": record.created_at.isoformat() if record.created_at else None,
        }

    def _package_changes(
        self, package_id: str, allowed_statuses: set[str]
    ) -> list[ModelChangeRecord]:
        member_ids = list(
            self.session.scalars(
                select(RuleCenterReleasePackageMember.change_id)
                .where(RuleCenterReleasePackageMember.package_id == package_id)
                .order_by(RuleCenterReleasePackageMember.sequence)
            ).all()
        )
        return self._changes(member_ids, allowed_statuses)

    def _active(self, asset_type: str, code: str):
        model = self._models[asset_type]
        return self.session.scalars(
            select(model).where(model.code == code, model.is_active.is_(True))
        ).first()

    def _repository(self, asset_type: str):
        if asset_type == "rule":
            return RuleDefinitionRepository(self.session)
        if asset_type == "rule_set":
            return RuleSetDefinitionRepository(self.session)
        return DecisionPipelineRepository(self.session)

    def _ordered(self, changes: list[ModelChangeRecord]) -> list[ModelChangeRecord]:
        return sorted(
            changes,
            key=lambda row: (self._asset_order[row.entity_type], row.template_key),
        )

    def _versioned_package(
        self, package_id: str, expected_row_version: int
    ) -> RuleCenterReleasePackage:
        package = self.session.get(RuleCenterReleasePackage, package_id)
        if package is None:
            raise LookupError("规则中心发布包不存在")
        if package.row_version != expected_row_version:
            raise ConcurrentUpdateError(
                f"发布包版本已变化，当前版本为 {package.row_version}"
            )
        return package

    def _commit_package(
        self,
        package: RuleCenterReleasePackage,
        event_type: str,
        actor_name: str,
        payload: dict,
    ) -> dict:
        try:
            self.session.flush()
            self.audit.append(
                "rule_center_release_package",
                package.id,
                event_type,
                actor_name,
                payload,
            )
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise ConcurrentUpdateError("规则中心发布包发生并发冲突，请刷新后重试") from exc
        self.session.refresh(package)
        return self._package_to_dict(package)

    def _package_to_dict(self, package: RuleCenterReleasePackage) -> dict:
        members = self.session.scalars(
            select(RuleCenterReleasePackageMember)
            .where(RuleCenterReleasePackageMember.package_id == package.id)
            .order_by(RuleCenterReleasePackageMember.sequence)
        ).all()
        latest_replay = self.session.scalars(
            select(RuleCenterReplayRun)
            .where(RuleCenterReplayRun.package_id == package.id)
            .order_by(RuleCenterReplayRun.created_at.desc(), RuleCenterReplayRun.id.desc())
        ).first()
        return {
            "id": package.id,
            "name": package.name,
            "change_reason": package.change_reason,
            "status": package.status,
            "config_hash": package.config_hash,
            "dependency_snapshot": deepcopy(package.dependency_snapshot_json),
            "impact": deepcopy(package.impact_json),
            "members": [
                {
                    "id": item.id,
                    "change_id": item.change_id,
                    "asset_type": item.asset_type,
                    "code": item.code,
                    "candidate_version": item.candidate_version,
                    "sequence": item.sequence,
                }
                for item in members
            ],
            "latest_replay": self._replay_to_dict(latest_replay) if latest_replay else None,
            "created_by": package.created_by,
            "created_by_name": package.created_by_name,
            "submitted_at": package.submitted_at.isoformat() if package.submitted_at else None,
            "reviewed_by": package.reviewed_by,
            "reviewed_by_name": package.reviewed_by_name,
            "reviewed_at": package.reviewed_at.isoformat() if package.reviewed_at else None,
            "review_comment": package.review_comment,
            "published_at": package.published_at.isoformat() if package.published_at else None,
            "row_version": package.row_version,
            "created_at": package.created_at.isoformat() if package.created_at else None,
            "updated_at": package.updated_at.isoformat() if package.updated_at else None,
        }
