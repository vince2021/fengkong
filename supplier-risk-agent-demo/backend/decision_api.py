"""Synchronous, version-pinned Decision API execution and evidence storage."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from time import perf_counter_ns
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.counterparty_repository import CounterpartyError, CounterpartyRepository
from backend.db_models import (
    CounterpartyRecord,
    DecisionExecutionRecord,
    DecisionPipelineDefinition,
    ModelReleaseRecord,
    TenantAssetBindingRecord,
    TenantRecord,
)
from backend.decision_input_policy import (
    DEFAULT_POLICY,
    decision_input_policy_hash,
    effective_decision_input_policy,
    normalize_decision_input_policy,
)
from backend.decision_input_readiness import assess_decision_input, compare_model_input_readiness
from backend.decision_rule_readiness import assess_rule_inputs
from backend.decision_screening_readiness import assess_screening_inputs, screening_input_evidence
from backend.decision_recovery import DecisionRecoveryError, resolve_recovery_origin
from backend.repository import (
    AuditRepository,
    DemoRepository,
    ModelGovernanceRepository,
    RuleCenterReplayDatasetRepository,
    content_hash,
)
from backend.schemas import DecisionExecuteRequest
from backend.security import Principal
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver
from backend.tenant_rollout_repository import TenantRolloutError, TenantRolloutRepository
from rating.decision_pipeline import run_decision_pipeline_sandbox


class DecisionApiError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int, details: dict | None = None, *, preserve_transaction: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        self.preserve_transaction = preserve_transaction


class DecisionExecutionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def get_by_request_id(self, tenant_id: str, request_id: str) -> DecisionExecutionRecord | None:
        return self.session.scalars(
            select(DecisionExecutionRecord).where(
                DecisionExecutionRecord.tenant_id == tenant_id,
                DecisionExecutionRecord.request_id == request_id,
            )
        ).first()

    def save(self, payload: dict, principal: Principal, *, commit: bool = True) -> DecisionExecutionRecord:
        record = DecisionExecutionRecord(
            id=str(uuid4()),
            tenant_id=principal.tenant_id,
            client_id=principal.client_id,
            request_id=payload["request_id"],
            request_hash=payload["request_hash"],
            trace_id=payload["trace_id"],
            counterparty_id=payload["counterparty_id"],
            request_json=deepcopy(payload["request"]),
            normalized_input_json=deepcopy(payload["input"]),
            input_hash=payload["input_hash"],
            model_key=payload["model_key"],
            model_version=payload["model_version"],
            model_config_hash=payload["model_config_hash"],
            pipeline_code=payload["pipeline_code"],
            pipeline_version=payload["pipeline_version"],
            pipeline_hash=payload["pipeline_hash"],
            asset_snapshot_json=deepcopy(payload["assets"]),
            assets_hash=payload["assets_hash"],
            result_json=deepcopy(payload["result"]),
            result_hash=payload["result_hash"],
            trace_json=deepcopy(payload["trace"]),
            trace_hash=payload["trace_hash"],
            evidence_hash=payload["evidence_hash"],
            elapsed_ms=payload["elapsed_ms"],
            created_by=principal.subject,
            created_by_name=principal.name,
        )
        if not commit:
            connection = self.session.connection()
            # sqlite legacy transaction control does not begin on SELECT.
            # Releasing an outermost SAVEPOINT would otherwise commit the item.
            if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN")
        savepoint = self.session.begin_nested() if not commit else None
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append(
                "decision_execution",
                f"{record.tenant_id}:{record.request_id}",
                "decision_execution_completed",
                principal.subject,
                {
                    "tenant_id": record.tenant_id,
                    "client_id": record.client_id,
                    "trace_id": record.trace_id,
                    "counterparty_id": record.counterparty_id,
                    "model_key": record.model_key,
                    "model_version": record.model_version,
                    "pipeline_code": record.pipeline_code,
                    "pipeline_version": record.pipeline_version,
                    "request_hash": record.request_hash,
                    "input_hash": record.input_hash,
                    "input_quality_hash": (record.trace_json.get("input") or {}).get("quality_evidence_hash"),
                    "model_readiness_hash": (record.trace_json.get("input") or {}).get("model_readiness_hash"),
                    "rule_readiness_hash": (record.trace_json.get("input") or {}).get("rule_readiness_hash"),
                    "screening_readiness_hash": (record.trace_json.get("input") or {}).get("screening_readiness_hash"),
                    "recovery_origin": (record.trace_json.get("input") or {}).get("recovery_origin"),
                    "assets_hash": record.assets_hash,
                    "result_hash": record.result_hash,
                    "trace_hash": record.trace_hash,
                    "evidence_hash": record.evidence_hash,
                },
            )
            if commit:
                self.session.commit()
            else:
                savepoint.commit()
        except IntegrityError:
            if savepoint is not None:
                savepoint.rollback()
            else:
                self.session.rollback()
            existing = self.get_by_request_id(record.tenant_id, record.request_id)
            if existing and existing.request_hash == record.request_hash:
                return existing
            raise DecisionApiError(
                "IDEMPOTENCY_CONFLICT",
                "request_id 已被不同请求内容占用",
                409,
                {"tenant_id": record.tenant_id, "request_id": record.request_id},
            )
        self.session.refresh(record)
        return record


def execute_decision(
    request: DecisionExecuteRequest,
    session: Session,
    demo_repository: DemoRepository,
    counterparty_repository: CounterpartyRepository,
    governance: ModelGovernanceRepository,
    principal: Principal,
    frozen_assets: dict | None = None,
    *, commit: bool = True, frozen_input: dict | None = None,
) -> tuple[dict, bool]:
    canonical_request = request.model_dump(mode="json", exclude_none=False)
    request_hash = content_hash(canonical_request)
    snapshot = None
    if frozen_input is not None:
        from backend.decision_input_snapshot import validate_input_snapshot, assert_execution_binding
        snapshot = validate_input_snapshot(frozen_input, request, principal.tenant_id)
        if snapshot["mode"] == "blocked":
            error = snapshot["error"]
            raise DecisionApiError(error["code"], error["message"], error["status_code"], error["details"])
        if snapshot["mode"] == "ready":
            current_policy = _resolve_input_quality_policy(request, session, principal)
            if current_policy != snapshot["enforcement_policy"]:
                raise DecisionApiError("DECISION_JOB_INPUT_POLICY_CHANGED", "排队后输入质量策略已变化，请保留原任务并按当前策略重新准备", 409)
    repository = DecisionExecutionRepository(session)
    existing = repository.get_by_request_id(principal.tenant_id, request.request_id)
    if existing:
        legacy_request = deepcopy(canonical_request)
        if legacy_request.get("input_evidence") == {
            "counterparty_import_batch_id": None,
            "require_quality_evidence": False,
        }:
            legacy_request.pop("input_evidence")
        legacy_request_hash = content_hash(legacy_request)
        if existing.request_hash not in {request_hash, legacy_request_hash}:
            raise DecisionApiError(
                "IDEMPOTENCY_CONFLICT",
                "相同 request_id 的请求内容发生变化，请使用新的 request_id",
                409,
                {
                    "tenant_id": principal.tenant_id,
                    "request_id": request.request_id,
                    "original_request_hash": existing.request_hash,
                    "incoming_request_hash": request_hash,
                },
            )
        if snapshot is not None:
            assert_execution_binding(existing, snapshot, frozen_assets)
        return serialize_execution(existing, idempotent=True), True
    if snapshot is not None and snapshot["mode"] == "reused_execution":
        assert_execution_binding(None, snapshot, frozen_assets)

    trace_id = str(uuid4())
    started_at = datetime.now(timezone.utc)
    started_ns = perf_counter_ns()
    recovery_origin = _resolve_recovery(request, session, principal)
    if snapshot is not None:
        counterparty, input_source = deepcopy(snapshot["input"]), snapshot["input_source"]
        input_quality_evidence = deepcopy(snapshot["quality_evidence"])
    else:
        counterparty, input_source = _resolve_input(request, counterparty_repository, principal)
        input_quality_policy = _resolve_input_quality_policy(request, session, principal)
        input_quality_evidence = _resolve_input_quality_evidence(
            request, session, principal, counterparty, input_source, input_quality_policy
        )
    input_quality_hash = content_hash(input_quality_evidence)
    assets = deepcopy(frozen_assets) if frozen_assets is not None else _resolve_assets(
        request, session, demo_repository, governance, principal.tenant_id, counterparty["id"]
    )
    input_hash = content_hash(counterparty)
    input_readiness = assess_decision_input(counterparty, assets)
    rule_readiness = assess_rule_inputs(counterparty, assets)
    if not input_readiness["ready_for_scoring"]:
        TenantRolloutRepository(session, demo_repository).complete_route(
            assets, None, max(1, round((perf_counter_ns() - started_ns) / 1_000_000)), "DECISION_INPUT_NOT_READY",
        )
        if commit:
            session.commit()
        else:
            session.flush()
        raise DecisionApiError(
            "DECISION_INPUT_NOT_READY", "模型输入未准备就绪，请按字段诊断补齐或修正", 422,
            {"trace_id": trace_id, "readiness": input_readiness}, preserve_transaction=not commit,
        )

    try:
        runtime = TenantRuntimeAssetResolver.pipeline_context(counterparty, assets)
    except TenantAssetError as exc:
        raise DecisionApiError(exc.code, exc.message, exc.status_code, exc.details) from exc
    result = run_decision_pipeline_sandbox(
        TenantRuntimeAssetResolver.execution_definition(assets["pipeline"]),
        {item["code"]: TenantRuntimeAssetResolver.execution_definition(item) for item in assets["rule_sets"]},
        {item["code"]: TenantRuntimeAssetResolver.execution_definition(item) for item in assets["rules"]},
        runtime,
    )
    if result is None:
        TenantRolloutRepository(session, demo_repository).complete_route(
            assets, None, max(1, round((perf_counter_ns() - started_ns) / 1_000_000)), "DECISION_EXECUTION_FAILED",
        )
        if commit:
            session.commit()
        else:
            session.flush()
        raise DecisionApiError(
            "DECISION_EXECUTION_FAILED",
            "固定版本决策管线无法完成执行，请检查阶段与规则依赖",
            500,
            {"trace_id": trace_id}, preserve_transaction=not commit,
        )
    if not result.get("ok"):
        TenantRolloutRepository(session, demo_repository).complete_route(
            assets, result, max(1, round((perf_counter_ns() - started_ns) / 1_000_000)), "DECISION_INPUT_INVALID",
        )
        if commit:
            session.commit()
        else:
            session.flush()
        raise DecisionApiError(
            "DECISION_INPUT_INVALID",
            str(result.get("error") or "输入数据不满足模型计算要求"),
            422,
            {"trace_id": trace_id, "counterparty_id": counterparty["id"],
                **({"input_errors": deepcopy(result["input_errors"])} if result.get("input_errors") else {})}, preserve_transaction=not commit,
        )

    completed_at = datetime.now(timezone.utc)
    elapsed_ms = max(1, round((perf_counter_ns() - started_ns) / 1_000_000))
    TenantRolloutRepository(session, demo_repository).complete_route(assets, result, elapsed_ms)
    screening_readiness = screening_input_evidence(counterparty, assets, runtime.get("indicator_screening"))
    result_hash = content_hash(result)
    assets_hash = content_hash(assets)
    trace = {
        "trace_id": trace_id,
        "status": "completed",
        "started_at": started_at.isoformat(),
        "completed_at": completed_at.isoformat(),
        "elapsed_ms": elapsed_ms,
        "request": {
            "tenant_id": principal.tenant_id,
            "client_id": principal.client_id,
            "request_id": request.request_id,
            "source_system": request.metadata.source_system,
            "scenario": request.metadata.scenario,
        },
        "input": {
            "source": input_source,
            "counterparty_id": counterparty["id"],
            "input_hash": input_hash,
            "quality_evidence": input_quality_evidence,
            "quality_evidence_hash": input_quality_hash,
            "model_readiness": input_readiness,
            "model_readiness_hash": input_readiness["readiness_hash"],
            "rule_readiness": rule_readiness,
            "rule_readiness_hash": rule_readiness["readiness_hash"],
            "screening_readiness": screening_readiness,
            "screening_readiness_hash": screening_readiness["readiness_hash"],
            "recovery_origin": recovery_origin,
        },
        "assets": _public_assets(assets),
        "pipeline": deepcopy(runtime.get("pipeline_trace", {})),
        "output": {
            "result_hash": result_hash,
            "rating": result.get("rating"),
            "access_strategy": result.get("access_strategy"),
            "final_admission": result.get("final_admission"),
        },
    }
    if snapshot is not None:
        from backend.decision_input_snapshot import input_capture_summary
        trace["input"]["batch_input_capture"] = input_capture_summary(frozen_input)
    trace_hash = content_hash(trace)
    evidence_hash = content_hash(
        {
            "request_hash": request_hash,
            "input_hash": input_hash,
            "input_quality_hash": input_quality_hash,
            "assets_hash": assets_hash,
            "result_hash": result_hash,
            "trace_hash": trace_hash,
        }
    )
    model = assets["model"]
    pipeline = assets["pipeline"]
    record = repository.save(
        {
            "request_id": request.request_id,
            "request_hash": request_hash,
            "trace_id": trace_id,
            "counterparty_id": counterparty["id"],
            "request": canonical_request,
            "input": counterparty,
            "input_hash": input_hash,
            "model_key": model["key"],
            "model_version": model["version"],
            "model_config_hash": model["runtime_config_hash"],
            "pipeline_code": pipeline["code"],
            "pipeline_version": int(pipeline["definition"]["version"]),
            "pipeline_hash": pipeline["config_hash"],
            "assets": assets,
            "assets_hash": assets_hash,
            "result": result,
            "result_hash": result_hash,
            "trace": trace,
            "trace_hash": trace_hash,
            "evidence_hash": evidence_hash,
            "elapsed_ms": elapsed_ms,
        },
        principal, commit=commit,
    )
    idempotent = record.trace_id != trace_id
    if idempotent and snapshot is not None:
        assert_execution_binding(record, snapshot, frozen_assets)
    return serialize_execution(record, idempotent=idempotent), idempotent


def preflight_decision_input(
    request: DecisionExecuteRequest, session: Session, demo_repository: DemoRepository,
    counterparty_repository: CounterpartyRepository, principal: Principal,
    *, comparison_input: dict | None = None,
) -> dict:
    """Resolve current catalog assets without routing, running, or saving a decision."""
    recovery_origin = _resolve_recovery(request, session, principal)
    counterparty, source = _resolve_input(request, counterparty_repository, principal)
    selection = request.assets
    try:
        assets = TenantRuntimeAssetResolver(TenantAssetRepository(session), demo_repository).resolve_graph(
            principal.tenant_id, selection.model_key.strip(),
            model_version=selection.model_version, pipeline_code=selection.pipeline_code,
            pipeline_version=selection.pipeline_version, rule_set_versions=selection.rule_set_versions,
            rule_versions=selection.rule_versions,
        )
    except TenantAssetError as exc:
        raise DecisionApiError(exc.code, exc.message, exc.status_code, exc.details) from exc
    policy = _resolve_input_quality_policy(request, session, principal)
    try:
        quality = _resolve_input_quality_evidence(request, session, principal, counterparty, source, policy)
        quality_gate = {"ready": True, "evidence": quality, "error": None}
    except DecisionApiError as exc:
        if exc.code != "DECISION_INPUT_QUALITY_REQUIRED":
            raise
        quality_gate = {"ready": False, "evidence": None, "error": {
            "code": exc.code, "message": exc.message, "details": exc.details,
        }}
    readiness = assess_decision_input(counterparty, assets)
    rule_readiness = assess_rule_inputs(counterparty, assets)
    try:
        screening_readiness = assess_screening_inputs(counterparty, assets)
    except TenantAssetError as exc:
        raise DecisionApiError(exc.code, exc.message, exc.status_code, exc.details) from exc
    result = {
        "tenant_id": principal.tenant_id, "request_id": request.request_id,
        "read_only": True, "input_source": source, "assets": _public_assets(assets),
        "readiness": readiness, "quality_gate": quality_gate,
        "rule_readiness": rule_readiness,
        "screening_readiness": screening_readiness,
        "recovery_origin": recovery_origin,
        "ready_for_execution_inputs": readiness["ready_for_scoring"] and quality_gate["ready"],
    }
    from backend.decision_supply_contract import build_supply_contract
    result["supply_contract"] = build_supply_contract(readiness, screening_readiness)
    if comparison_input is not None:
        # Internal candidate supplied by the controlled draft service, using this exact graph.
        # It does not inherit the current profile's quality gate or become execution input.
        result["input_comparison"] = compare_model_input_readiness(readiness, assess_decision_input(comparison_input, assets))
        from backend.decision_screening_readiness import compare_screening_inputs
        result["screening_comparison"] = compare_screening_inputs(screening_readiness, assess_screening_inputs(comparison_input, assets))
    return result


def get_decision_contract(session: Session, demo_repository: DemoRepository, tenant_id: str) -> dict:
    repository = TenantAssetRepository(session)
    resolver = TenantRuntimeAssetResolver(repository, demo_repository)
    unavailable_assets: list[dict] = []

    model_keys = resolver.candidate_model_keys(tenant_id)
    models = []
    for model_key in sorted(model_keys):
        try:
            model = resolver.resolve_model(tenant_id, model_key)
        except TenantAssetError as exc:
            unavailable_assets.append(_contract_asset_error("model", model_key, exc))
            continue
        config = model["config"]
        public = resolver.public_asset(model) or {}
        version = {
            **public,
            "version": model["version"],
            "name": config.get("name", model_key),
            "config_hash": model["config_hash"],
            "runtime_config_hash": model["runtime_config_hash"],
            "pipeline_code": config.get("decision_pipeline_code"),
            "scorecard": resolver.public_asset(model.get("scorecard")),
        }
        models.append(
            {
                "key": model_key,
                "name": version["name"],
                "active_version": model["version"],
                "source_scope": model["source_scope"],
                "resolution_hash": model["resolution_hash"],
                "versions": [version],
            }
        )

    pipeline_codes = set(
        session.scalars(
            select(DecisionPipelineDefinition.code)
            .where(DecisionPipelineDefinition.status == "published")
            .distinct()
        ).all()
    )
    pipeline_codes.update(
        session.scalars(
            select(TenantAssetBindingRecord.asset_code).where(
                TenantAssetBindingRecord.tenant_id == tenant_id,
                TenantAssetBindingRecord.asset_type == "pipeline",
            )
        ).all()
    )
    pipelines = []
    for pipeline_code in sorted(pipeline_codes):
        try:
            resolved = repository.resolve(tenant_id, "pipeline", pipeline_code)
        except TenantAssetError as exc:
            unavailable_assets.append(_contract_asset_error("pipeline", pipeline_code, exc))
            continue
        definition = deepcopy(resolved["config"])
        stages = definition.get("stages_json") or []
        public = resolver.public_asset(resolver.runtime_asset(resolved, definition)) or {}
        pipelines.append(
            {
                **public,
                "code": resolved["asset_code"],
                "name": definition.get("name", resolved["asset_name"]),
                "version": public["version"],
                "is_active": True,
                "stages": stages,
                "rule_set_codes": [
                    str(stage.get("rule_set_code"))
                    for stage in stages
                    if isinstance(stage, dict) and stage.get("rule_set_code")
                ],
            }
        )
    tenant = session.get(TenantRecord, tenant_id)
    policy = normalize_decision_input_policy(tenant.decision_input_policy_json if tenant else DEFAULT_POLICY)
    policy_hash = decision_input_policy_hash(policy)
    if tenant and tenant.decision_input_policy_hash != policy_hash:
        raise DecisionApiError(
            "DECISION_INPUT_POLICY_INVALID",
            "租户决策输入质量策略完整性校验失败",
            503,
            {"tenant_id": tenant_id},
        )
    return {
        "contract_version": "2026-10-10-r9",
        "tenant_id": tenant_id,
        "endpoint": "POST /api/v1/decisions",
        "idempotency": "相同 request_id 与相同请求哈希返回原结果；请求内容变化返回 409 IDEMPOTENCY_CONFLICT。",
        "version_policy": "只允许使用当前租户目录解析版本；省略版本时由目录解析，显式版本不一致返回 ASSET_VERSION_NOT_ALLOWED。",
        "input_modes": ["counterparty_id", "input"],
        "batch_recovery": {
            "readiness_endpoint": "GET /api/v1/decision-jobs/{job_id}/recovery-readiness",
            "execute_endpoint": "POST /api/v1/decision-jobs/{job_id}/recover",
            "permissions": ["decision_api:execute", "decision_api:recover"],
            "request_contract": "DecisionJobRecover", "requires_expired_lease": True,
            "preserves_settled_items": True, "automatic_retry": False,
        },
        "batch_input_readiness": {
            "endpoint": "POST /api/v1/decision-jobs/input-readiness",
            "schema_version": "decision-batch-input-readiness-v1", "max_items": 100,
            "request_contract": "DecisionJobCreate", "read_only": True,
            "reserves_identifiers": False, "freezes_assets": False,
        },
        "input_readiness": {
            "endpoint": "POST /api/v1/decisions/input-readiness",
            "schema_version": "decision-model-input-readiness-v1",
            "scope": "scoring_inputs_only", "read_only": True,
            "does_not_create_rollout_route": True,
            "rule_dependency_diagnostics": "static_only_no_enforcement",
            "screening_input_diagnostics": "shared_frozen_evaluator_no_enforcement",
            "screening_schema_version": "decision-screening-input-evidence-v1",
            "model_field_contract_version": "decision-model-input-contract-v1",
            "model_field_contract_scope": "informational_no_conversion_no_new_enforcement",
        },
        "input_quality_policy": {
            "schema_version": "decision-input-quality-policy-v1",
            "automatic_platform_lookup": True,
            "inline_input_requires_explicit_batch": True,
            "strict_flag": "input_evidence.require_quality_evidence",
            "caller_can_relax": False,
            "policy_version": tenant.decision_input_policy_version if tenant else 1,
            "config_hash": policy_hash,
            "default_mode": policy["default_mode"],
            "scenario_modes": policy["scenario_modes"],
        },
        "error_codes": [
            "DECISION_REQUEST_INVALID",
            "DECISION_INPUT_INVALID",
            "DECISION_INPUT_NOT_READY",
            "DECISION_INPUT_QUALITY_REQUIRED",
            "DECISION_INPUT_POLICY_INVALID",
            "ASSET_VERSION_NOT_FOUND",
            "ASSET_VERSION_NOT_ALLOWED",
            "ASSET_SNAPSHOT_INCOMPLETE",
            "ASSET_INTEGRITY_FAILED",
            "ASSET_DEPENDENCY_INVALID",
            "DECISION_RECOVERY_ORIGIN_INVALID",
            "DECISION_RECOVERY_NOT_ALLOWED",
            "DECISION_RECOVERY_ITEM_NOT_FOUND",
            "DECISION_RECOVERY_INTEGRITY_FAILED",
            "IDEMPOTENCY_CONFLICT",
            "DECISION_NOT_FOUND",
            "DECISION_EXECUTION_FAILED",
        ],
        "models": models,
        "pipelines": pipelines,
        "unavailable_assets": unavailable_assets,
    }


def _resolve_recovery(request: DecisionExecuteRequest, session: Session, principal: Principal) -> dict | None:
    try:
        return resolve_recovery_origin(session, principal.tenant_id, request.model_dump(mode="json"))
    except DecisionRecoveryError as exc:
        raise DecisionApiError(exc.code, exc.message, exc.status_code) from exc


def _contract_asset_error(asset_type: str, asset_code: str, error: TenantAssetError) -> dict:
    return {
        "asset_type": asset_type,
        "asset_code": asset_code,
        "code": error.code,
        "message": error.message,
    }


def get_sandbox_package(demo_repository: DemoRepository, contract: dict | None = None) -> dict:
    samples = demo_repository.list_counterparties()[:6]
    contract_models = (contract or {}).get("models") or []
    model = next((item for item in contract_models if item["key"] == "general"), None)
    if model is None and contract_models:
        model = contract_models[0]
    model_version = (model or {}).get("versions", [{}])[0]
    contract_pipelines = (contract or {}).get("pipelines") or []
    pipeline = next(
        (item for item in contract_pipelines if item["code"] == model_version.get("pipeline_code")),
        contract_pipelines[0] if contract_pipelines else None,
    )
    return {
        "environment": "sandbox",
        "production_credentials_exposed": False,
        "notice": "沙箱仅用于字段映射、版本锁定和联调验证，不连接客户生产密钥。",
        "samples": [
            {
                "counterparty_id": item["id"],
                "name": item["name"],
                "counterparty_type": item["counterparty_type"],
                "current_rating": item.get("current_rating"),
                "input": item,
            }
            for item in samples
        ],
        "request_example": {
            "request_id": "ERP-DECISION-20260903-001",
            "counterparty_id": samples[0]["id"] if samples else None,
            "input": None,
            "input_evidence": {
                "counterparty_import_batch_id": None,
                "require_quality_evidence": False,
            },
            "assets": {
                "model_key": (model or {}).get("key", "general"),
                "model_version": model_version.get("version", "MCR-20260711-001"),
                "pipeline_code": (pipeline or {}).get("code", "PIPELINE-GENERAL"),
                "pipeline_version": (pipeline or {}).get("version", 1),
                "rule_set_versions": {},
                "rule_versions": {},
            },
            "metadata": {"source_system": "ERP", "scenario": "supplier_admission"},
        },
    }


def serialize_execution(record: DecisionExecutionRecord, idempotent: bool = False) -> dict:
    input_trace = deepcopy(record.trace_json.get("input") or {})
    return {
        "tenant_id": record.tenant_id,
        "client_id": record.client_id,
        "request_id": record.request_id,
        "trace_id": record.trace_id,
        "status": "completed",
        "idempotent": idempotent,
        "counterparty_id": record.counterparty_id,
        "decision": deepcopy(record.result_json),
        "assets": _public_assets(record.asset_snapshot_json),
        "trace": deepcopy(record.trace_json),
        "evidence": {
            "request_hash": record.request_hash,
            "input_hash": record.input_hash,
            "input_quality_hash": input_trace.get("quality_evidence_hash") or content_hash(
                input_trace.get("quality_evidence") or {}
            ),
            "assets_hash": record.assets_hash,
            "result_hash": record.result_hash,
            "trace_hash": record.trace_hash,
            "evidence_hash": record.evidence_hash,
        },
        "elapsed_ms": record.elapsed_ms,
        "created_by": record.created_by,
        "created_by_name": record.created_by_name,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _resolve_input(
    request: DecisionExecuteRequest,
    counterparty_repository: CounterpartyRepository,
    principal: Principal,
) -> tuple[dict, str]:
    if request.counterparty_id:
        try:
            counterparty = counterparty_repository.get(principal.tenant_id, request.counterparty_id)
        except CounterpartyError as exc:
            raise DecisionApiError(
                "DECISION_INPUT_INVALID",
                "指定的租户客商不存在或不可用",
                422,
                {"counterparty_id": request.counterparty_id},
            ) from exc
        return counterparty, "platform_counterparty"

    counterparty = deepcopy(request.input or {})
    required = [key for key in ("id", "name", "counterparty_type") if not counterparty.get(key)]
    if required:
        raise DecisionApiError(
            "DECISION_INPUT_INVALID",
            "规范化企业输入缺少必填字段",
            422,
            {"missing_fields": required},
        )
    if counterparty["counterparty_type"] not in {"supplier", "customer"}:
        raise DecisionApiError(
            "DECISION_INPUT_INVALID",
            "counterparty_type 仅支持 supplier 或 customer",
            422,
            {"field": "counterparty_type"},
        )
    for section in ("external", "internal", "financial"):
        value = counterparty.setdefault(section, {})
        if not isinstance(value, dict):
            raise DecisionApiError(
                "DECISION_INPUT_INVALID",
                f"{section} 必须是 JSON 对象",
                422,
                {"field": section},
            )
    return counterparty, "inline_input"


def _resolve_input_quality_evidence(
    request: DecisionExecuteRequest,
    session: Session,
    principal: Principal,
    counterparty: dict,
    input_source: str,
    enforcement_policy: dict,
) -> dict:
    repository = RuleCenterReplayDatasetRepository(session)
    batch_id = request.input_evidence.counterparty_import_batch_id
    verified = None
    reason = "INLINE_SOURCE_NOT_DECLARED" if input_source == "inline_input" else "PLATFORM_SOURCE_NOT_BATCH_IMPORTED"
    try:
        if batch_id:
            verified = repository.verified_quality_source(principal.tenant_id, batch_id)
        elif input_source == "platform_counterparty" and counterparty.get("source_type") == "batch_import":
            stored_counterparty = session.scalars(select(CounterpartyRecord).where(
                CounterpartyRecord.tenant_id == principal.tenant_id,
                CounterpartyRecord.counterparty_id == str(counterparty["id"]),
            )).first()
            verified = repository.latest_quality_source_for_counterparty(
                principal.tenant_id,
                str(counterparty["id"]),
                stored_counterparty.profile_hash if stored_counterparty else "",
            )
            if verified is None:
                reason = "VERIFIED_IMPORT_SOURCE_NOT_FOUND"
    except (LookupError, ValueError) as exc:
        raise DecisionApiError(
            "DECISION_INPUT_QUALITY_REQUIRED",
            "输入质量证据校验失败",
            422,
            {"counterparty_id": counterparty["id"], "reason": str(exc)},
        ) from exc

    if verified and str(counterparty["id"]) not in verified["counterparty_ids"]:
        raise DecisionApiError(
            "DECISION_INPUT_QUALITY_REQUIRED",
            "输入主体不属于指定的客商导入批次",
            422,
            {"counterparty_id": counterparty["id"], "counterparty_import_batch_id": batch_id},
        )
    expected_profile_hash = (
        verified["profile_hashes"].get(str(counterparty["id"])) if verified else None
    )
    actual_profile_hash = (
        session.scalars(select(CounterpartyRecord.profile_hash).where(
            CounterpartyRecord.tenant_id == principal.tenant_id,
            CounterpartyRecord.counterparty_id == str(counterparty["id"]),
        )).first()
        if input_source == "platform_counterparty"
        else repository.quality_profile_hash(counterparty)
    )
    if verified and expected_profile_hash != actual_profile_hash:
        raise DecisionApiError(
            "DECISION_INPUT_QUALITY_REQUIRED",
            "输入主体当前画像与指定导入批次不一致",
            422,
            {"counterparty_id": counterparty["id"], "counterparty_import_batch_id": batch_id},
        )
    if verified:
        return {
            "schema_version": "decision-input-quality-evidence-v1",
            "status": "verified",
            "source_mode": "explicit_batch" if batch_id else "automatic_platform_lookup",
            "required": enforcement_policy["effective_mode"] == "required",
            "enforcement_policy": deepcopy(enforcement_policy),
            "counterparty_import": verified["public"],
            "subject_linkage": {
                "counterparty_id": str(counterparty["id"]),
                "matched": True,
                "profile_hash": actual_profile_hash,
            },
        }

    if enforcement_policy["effective_mode"] == "required":
        raise DecisionApiError(
            "DECISION_INPUT_QUALITY_REQUIRED",
            "当前输入没有已通过数据合同的质量证据",
            422,
            {
                "counterparty_id": counterparty["id"],
                "reason": reason,
                "policy_version": enforcement_policy["policy_version"],
                "policy_hash": enforcement_policy["config_hash"],
                "platform_mode": enforcement_policy["platform_mode"],
                "caller_mode": enforcement_policy["caller_mode"],
            },
        )
    return {
        "schema_version": "decision-input-quality-evidence-v1",
        "status": "not_bound",
        "source_mode": "not_bound",
        "required": False,
        "enforcement_policy": deepcopy(enforcement_policy),
        "reason": reason,
        "counterparty_import": None,
        "subject_linkage": {
            "counterparty_id": str(counterparty["id"]),
            "matched": False,
        },
    }


def _resolve_input_quality_policy(
    request: DecisionExecuteRequest,
    session: Session,
    principal: Principal,
) -> dict:
    tenant = session.get(TenantRecord, principal.tenant_id)
    if tenant is None:
        raise DecisionApiError(
            "DECISION_INPUT_POLICY_INVALID",
            "当前认证租户没有可解析的决策输入质量策略",
            503,
            {"tenant_id": principal.tenant_id},
        )
    try:
        return effective_decision_input_policy(
            principal.tenant_id,
            request.metadata.scenario,
            request.input_evidence.require_quality_evidence,
            tenant.decision_input_policy_json,
            tenant.decision_input_policy_version,
            tenant.decision_input_policy_hash,
        )
    except ValueError as exc:
        raise DecisionApiError(
            "DECISION_INPUT_POLICY_INVALID",
            "租户决策输入质量策略完整性校验失败",
            503,
            {"tenant_id": principal.tenant_id, "reason": str(exc)},
        ) from exc


def _resolve_assets(
    request: DecisionExecuteRequest,
    session: Session,
    demo_repository: DemoRepository,
    governance: ModelGovernanceRepository,
    tenant_id: str,
    routing_key: str,
) -> dict:
    del governance
    selection = request.assets
    try:
        return TenantRuntimeAssetResolver(
            TenantAssetRepository(session), demo_repository
        ).resolve_routed_graph(
            tenant_id, selection.model_key.strip(), routing_key, "decision_api", request.request_id,
            model_version=selection.model_version,
            pipeline_code=selection.pipeline_code,
            pipeline_version=selection.pipeline_version,
            rule_set_versions=selection.rule_set_versions,
            rule_versions=selection.rule_versions,
        )
    except (TenantAssetError, TenantRolloutError) as exc:
        raise DecisionApiError(exc.code, exc.message, exc.status_code, exc.details) from exc


def _public_assets(assets: dict) -> dict:
    return TenantRuntimeAssetResolver.public_snapshot(assets)
