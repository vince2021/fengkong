"""Read-only candidate contract impact using the ordinary tenant asset resolver."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone

from backend.decision_input_readiness import assess_decision_input
from backend.decision_screening_readiness import screening_input_fields
from backend.decision_supply_contract import build_supply_contract
from backend.repository import content_hash
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from backend.tenant_runtime_assets import TenantRuntimeAssetResolver


class _CandidateCatalog(TenantAssetRepository):
    def __init__(self, repository, record):
        super().__init__(repository.session)
        self.record = record
        self.referenced = False

    def resolve(self, tenant_id, asset_type, asset_code, requested_version=None, allow_historical=False):
        current = super().resolve(tenant_id, asset_type, asset_code, requested_version=requested_version,
                                  allow_historical=allow_historical)
        asset_type, asset_code = current["asset_type"], current["asset_code"]
        record = self.record
        if (tenant_id, asset_type, asset_code) != (record.tenant_id, record.asset_type, record.asset_code):
            return current
        self.referenced = True
        return self._resolution(tenant_id=tenant_id, asset_type=asset_type, asset_code=asset_code,
            asset_name=str(record.config_json.get("name") or asset_code), source_scope="tenant_override_candidate",
            asset_id=record.id, version=f"tenant-v{record.version}", config_hash=record.config_hash,
            config=record.config_json, binding_id=current.get("binding_id"), override_id=record.id)


class _CandidateRuntimeResolver(TenantRuntimeAssetResolver):
    """Only this read-only preview may substitute an unapproved dependency."""

    def _resolve_bound_scorecard(self, tenant_id, binding):
        record = self.repository.record
        code = self.repository._normalize_code("scorecard", str(binding["code"]))
        if (tenant_id, "scorecard", code) == (record.tenant_id, record.asset_type, record.asset_code):
            # _CandidateCatalog checks the real authorized dependency first,
            # then substitutes the validated draft exclusively for comparison.
            return self.repository.resolve(tenant_id, "scorecard", code,
                requested_version=str(binding["version"]), allow_historical=True)
        return super()._resolve_bound_scorecard(tenant_id, binding)


def _supply(graph: dict) -> dict:
    # Empty input is used only to enumerate the scoring contract; statuses and
    # missing-value/bin results are discarded. No model or screening is executed.
    return build_supply_contract(assess_decision_input({}, graph), {"input_fields": screening_input_fields(graph)})


def _validated_candidate(repository, principal, override_id, expected_row_version):
    record = repository._tenant_override(override_id, principal.tenant_id)
    repository._check_version(record.row_version, expected_row_version, "租户覆盖版本")
    if record.status not in {"draft", "rejected", "pending_review"}:
        raise TenantAssetError("TENANT_OVERRIDE_IMMUTABLE", "仅检查草稿、驳回或待复核的候选版本", 422)
    if record.asset_type not in {"indicator", "scorecard", "model"}:
        raise TenantAssetError("INPUT_CONTRACT_PREVIEW_UNSUPPORTED", "当前口径检查支持指标、评分卡和模型候选", 422)
    binding = repository._binding(principal.tenant_id, record.asset_type, record.asset_code)
    if binding is None or binding.status != "active" or not binding.allow_tenant_override:
        raise TenantAssetError("TENANT_OVERRIDE_NOT_ALLOWED", "目录已停用或未开启覆盖，不能检查候选运行口径", 422)
    repository._require_entitlement(principal.tenant_id, record.asset_type, record.asset_code)
    if content_hash(record.config_json) != record.config_hash:
        raise TenantAssetError("ASSET_INTEGRITY_FAILED", "候选配置哈希不一致", 409)
    repository._validate_override_config(record.asset_type, record.asset_code, record.config_json)
    return record


def _candidate_identity(record) -> dict:
    return {"override_id": record.id, "asset_type": record.asset_type, "asset_code": record.asset_code,
        "version": f"tenant-v{record.version}", "row_version": record.row_version, "config_hash": record.config_hash}


def _comparison(before, after, referenced) -> dict:
    old = {field["field_path"]: field for field in before["fields"]}
    new = {field["field_path"]: field for field in after["fields"]}
    changes = [{"field_path": path, "before": deepcopy(old.get(path)), "after": deepcopy(new.get(path))}
        for path in sorted(old.keys() | new.keys()) if old.get(path) != new.get(path)]
    conflicts_before = {path for path, field in old.items() if field["conflict_dimensions"]}
    conflicts_after = {path for path, field in new.items() if field["conflict_dimensions"]}
    return {
        "referenced": referenced,
        "status": "not_referenced" if not referenced else "conflicts_detected" if conflicts_after else "no_detected_conflicts",
        "before": before, "after": after, "field_changes": changes,
        "new_conflict_fields": sorted(conflicts_after - conflicts_before),
        "resolved_conflict_fields": sorted(conflicts_before - conflicts_after),
        "remaining_conflict_fields": sorted(conflicts_after & conflicts_before),
    }


def preview_override_input_contract(repository, demo_repository, principal, override_id, request) -> dict:
    record = _validated_candidate(repository, principal, override_id, request.expected_row_version)
    selection = request.assets.model_dump()
    tenant_id = principal.tenant_id
    current_graph = TenantRuntimeAssetResolver(repository, demo_repository).resolve_graph(tenant_id, **selection)
    candidate_catalog = _CandidateCatalog(repository, record)
    candidate_graph = _CandidateRuntimeResolver(candidate_catalog, demo_repository).resolve_graph(tenant_id, **selection)
    payload = {
        "schema_version": "tenant-input-contract-preview-v1", "read_only": True,
        "scope": "selected_model_and_pipeline_only", "tenant_id": tenant_id,
        "candidate": _candidate_identity(record), "selection": selection,
        **_comparison(_supply(current_graph), _supply(candidate_graph), candidate_catalog.referenced),
        "limitations": ["仅检查所选模型及管线，未枚举全部依赖消费者；无冲突不代表可发布或已完成全平台影响验证。",
            "使用已保存候选与当前授权目录，不保存配置、发布、评分、筛查或生成决策。",
            "变更候选或依赖后须重新检查；独立批准仍由现有治理流程完成，此结果不作为自动批准凭证。",
            "不检查原始资料真实性、业务阈值有效性或规则表达式的数据口径。"],
    }
    return {**payload, "preview_hash": content_hash(payload)}


def preview_override_consumers(repository, demo_repository, principal, override_id, request) -> dict:
    """Enumerate current default model routes; never claim historical/routed coverage."""
    record = _validated_candidate(repository, principal, override_id, request.expected_row_version)
    catalog = repository.list_catalog(principal, "model")
    names = {item["key"]: item["name"] for item in demo_repository.list_templates()}
    names.update({item["asset_code"]: item["asset_name"] for item in catalog["items"]})
    keys = sorted(names)
    selected = keys[request.offset:request.offset + request.limit]
    rows = []
    for key in selected:
        row = {"model_key": key, "model_name": names[key]}
        phase = "current"
        candidate_catalog = _CandidateCatalog(repository, record)
        try:
            current = TenantRuntimeAssetResolver(repository, demo_repository).resolve_rating(principal.tenant_id, key)
            phase = "candidate"
            candidate = _CandidateRuntimeResolver(candidate_catalog, demo_repository).resolve_rating(principal.tenant_id, key)
            phase = "comparison"
            comparison = _comparison(_supply(current), _supply(candidate), candidate_catalog.referenced)
            row.update({key: value for key, value in comparison.items() if key not in {"before", "after", "field_changes"}})
            row.update({
                "changed_fields": [item["field_path"] for item in comparison["field_changes"]],
                "before_asset_resolution_hash": current["resolution_hash"],
                "after_asset_resolution_hash": candidate["resolution_hash"],
                "current_model_version": current["model"]["version"],
                "current_pipeline": {"code": current["pipeline"]["code"], "version": current["pipeline"]["version"]} if current.get("pipeline") else None,
                "candidate_conflicts": [field for field in comparison["after"]["fields"] if field["conflict_dimensions"]],
                "error": None,
            })
        except TenantAssetError as exc:
            excluded = phase == "current" and exc.code == "ASSET_NOT_ENTITLED"
            row.update({"status": "not_authorized" if excluded else f"{phase}_unavailable", "referenced": None,
                "error": {"phase": phase, "code": exc.code, "message": exc.message}})
        except (KeyError, TypeError, ValueError):
            row.update({"status": f"{phase}_unavailable", "referenced": None,
                "error": {"phase": phase, "code": "INPUT_CONTRACT_COMPARISON_FAILED",
                    "message": "运行配置无法完成口径检查，请核对依赖配置后重新检查"}})
        rows.append(row)
    checked = [row for row in rows if row["error"] is None]
    failed = [row for row in rows if row["error"] and row["status"] != "not_authorized"]
    excluded = [row for row in rows if row["status"] == "not_authorized"]
    remaining = max(0, len(keys) - request.offset - len(rows))
    complete = request.offset == 0 and remaining == 0 and not failed and bool(checked)
    payload = {
        "schema_version": "tenant-input-contract-consumers-v1", "read_only": True,
        "scope": "current_model_default_routes", "tenant_id": principal.tenant_id,
        "checked_at": datetime.now(timezone.utc).isoformat(), "candidate": _candidate_identity(record),
        "status": "incomplete" if not complete else "conflicts_detected" if any(row["status"] == "conflicts_detected" for row in checked)
            else "no_detected_conflicts" if any(row["referenced"] for row in checked) else "not_referenced",
        "coverage": {"total_models": len(keys), "offset": request.offset, "limit": request.limit,
            "returned_models": len(rows), "remaining_models": remaining, "coverage_complete": complete,
            "checked_models": len(checked), "failed_models": len(failed), "excluded_models": len(excluded),
            "referenced_models": sum(bool(row["referenced"]) for row in checked),
            "conflicting_models": sum(row["status"] == "conflicts_detected" for row in checked)},
        "models": rows,
        "limitations": ["只枚举当前租户模型目录与兼容模板的默认运行链，按真实授权、固定订阅及覆盖优先级解析。",
            "不覆盖显式自选管线、历史/冻结快照、在途任务、灰度固定图或其他租户；未引用只针对本次已检查范围。",
            "未授权模型不进入检查；解析失败或分页未完成时不得据此认定没有影响。",
            "结果为当前诊断，不执行评分、筛查、决策、发布或写入；不是强制发布门禁或自动批准凭证。",
            "依赖或候选变化后需重新检查；不验证资料真实性、标签有效性及规则变量统计口径。"],
    }
    return {**payload, "preview_hash": content_hash(payload)}
