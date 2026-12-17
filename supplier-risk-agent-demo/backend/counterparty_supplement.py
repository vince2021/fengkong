"""Read-only, model-bound supplementation drafts carried through ordinary imports."""
from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from backend.counterparty_repository import CounterpartyError, CounterpartyRepository
from backend.counterparty_schemas import CounterpartyCreate, CounterpartyIdentifier
from backend.repository import content_hash
from backend.schemas import DecisionAssetSelection, DecisionExecuteRequest

SCHEMA = "counterparty-supplement-import-v1"
Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Path = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class SupplementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assets: DecisionAssetSelection
    readiness_hash: Hash
    values: dict[Path, Any] = Field(min_length=1, max_length=200)


class SupplementBaseline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_version: int = Field(strict=True, ge=1)
    profile_hash: Hash


class SupplementDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["counterparty-supplement-import-v1"]
    tenant_id: str
    records: list[dict[str, Any]] = Field(min_length=1, max_length=500)
    baselines: dict[CounterpartyIdentifier, SupplementBaseline] = Field(min_length=1, max_length=500)
    patches: dict[CounterpartyIdentifier, dict[Path, Any]] = Field(min_length=1, max_length=500)


def canonical_record(record) -> dict:
    """Keep the storage extensions container; public views flatten this container."""
    return {
        "counterparty_id": record.counterparty_id, "credit_code": record.credit_code,
        "name": record.name, "counterparty_type": record.counterparty_type,
        "industry": record.industry, "cooperation_status": record.cooperation_status,
        "is_key_counterparty": record.is_key_counterparty,
        "requested_limit": float(record.requested_limit), "current_limit": float(record.current_limit),
        "current_payment_term_days": record.current_payment_term_days,
        "current_rating": record.current_rating, "current_segment": record.current_segment,
        "external": deepcopy(record.external_json or {}), "internal": deepcopy(record.internal_json or {}),
        "financial": deepcopy(record.financial_json or {}), "extensions": deepcopy(record.extensions_json or {}),
    }


def _safe_path(path: str) -> bool:
    return len(path) <= 256 and all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part)
        and part not in {"__proto__", "prototype", "constructor"} for part in path.split("."))


def _numbers(value: Any) -> None:
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        if abs(value) > 9007199254740991 and (isinstance(value, int) or value.is_integer()) or not math.isfinite(value):
            raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_VALUE_INVALID", "补数包含非有限数或不安全整数", 422)
    if isinstance(value, dict):
        for item in value.values():
            _numbers(item)
    if isinstance(value, list):
        for item in value:
            _numbers(item)


def merge_supplement(base: dict, values: dict) -> tuple[dict, list[dict]]:
    merged = deepcopy(base)
    changes: list[dict] = []
    paths = list(values)
    if len(paths) > 200 or any(not _safe_path(path) for path in paths):
        raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_PATH_INVALID", "补数字段路径不受支持", 422)
    for index, path in enumerate(paths):
        if any(path.startswith(other + ".") or other.startswith(path + ".") for other in paths[:index]):
            raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_PATH_INVALID", "补数字段存在父子路径冲突", 422)

    def provided(value: Any) -> bool:
        return any(provided(item) for item in value.values()) if isinstance(value, dict) else value is not None

    def apply(container: dict, key: str, value: Any, path: str) -> None:
        if not provided(value):
            return  # Omitted/unknown is never a deletion request.
        _numbers(value)
        old = container.get(key)
        if isinstance(value, dict):
            if key in container and old is not None and not isinstance(old, dict):
                raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_SHAPE_CONFLICT", f"{path}已有非对象资料，不能直接合并", 422)
            target = container.setdefault(key, {})
            if target is None:
                target = container[key] = {}
            for child, child_value in value.items():
                if not isinstance(child, str) or not _safe_path(child) or "." in child:
                    raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_PATH_INVALID", "补数对象含不支持的键", 422)
                apply(target, child, child_value, f"{path}.{child}")
            return
        if isinstance(old, dict):
            raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_SHAPE_CONFLICT", f"{path}已有对象资料，不能替换为单值", 422)
        if isinstance(value, str) and not value.strip():
            raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_VALUE_INVALID", "空白文本不是清空指令，请保持未提供", 422)
        if key not in container or content_hash(old) != content_hash(value):
            changes.append({"field_path": path, "before_present": key in container, "before": deepcopy(old), "after": deepcopy(value)})
            container[key] = deepcopy(value)

    for path, value in values.items():
        if path in {"counterparty_id", "credit_code", "name", "counterparty_type"}:
            if value is not None and value != base[path]:
                raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_IDENTITY_MISMATCH", "填写的主体资料与当前所选客商不一致，不能作为该客商补数", 422)
            continue
        parts = path.split(".")
        if path != "requested_limit" and parts[0] not in {"external", "internal", "financial", "extensions"}:
            raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_PATH_INVALID", "补数只允许评分原始资料，不修改当前评级、授信台账或身份", 422)
        if not provided(value):
            continue
        current = merged
        for part in parts[:-1]:
            if part not in current or current[part] is None:
                current[part] = {}
            if not isinstance(current[part], dict):
                raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_SHAPE_CONFLICT", f"{path}的父路径已有非对象资料", 422)
            current = current[part]
        apply(current, parts[-1], value, path)
    # Reuse the same master-data contract as the subsequent atomic import.
    try:
        normalized = CounterpartyCreate.model_validate({**merged, "reason": "受控存量模型补数草稿"}).model_dump(exclude={"reason"})
    except ValidationError as exc:
        raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_VALUE_INVALID", "补数不符合客商主数据合同，请核对类型、范围及扩展字段", 422) from exc
    return normalized, changes


def prepare_supplement(repository: CounterpartyRepository, demo_repository, principal, counterparty_id: str, request: SupplementRequest) -> dict:
    from backend.decision_api import preflight_decision_input
    record = repository._record(principal.tenant_id, counterparty_id)
    base = canonical_record(record)
    merged, changes = merge_supplement(base, request.values)
    # Match the public runtime projection: extensions are flattened, while standard
    # fields and read-baseline metadata retain precedence. Nothing is attached or saved.
    candidate = repository._view(record)
    for key in base["extensions"]:
        candidate.pop(key, None)
    candidate.update(deepcopy(merged["extensions"]))
    candidate.update({key: deepcopy(value) for key, value in merged.items() if key not in {"extensions", "counterparty_id"}})
    candidate["id"] = merged["counterparty_id"]
    decision_request = DecisionExecuteRequest.model_validate({
        "request_id": f"CP-SUPPLEMENT-{uuid4()}", "counterparty_id": counterparty_id,
        "assets": request.assets.model_dump(), "metadata": {"source_system": "MODEL-SUPPLEMENT-PREVIEW", "scenario": "enterprise_rating"},
    })
    report = preflight_decision_input(decision_request, repository.session, demo_repository, repository, principal, comparison_input=candidate)
    if report["readiness"]["readiness_hash"] != request.readiness_hash:
        raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_BASELINE_STALE", "当前画像、模型或字段合同已变化，请重新检查资料后准备补数", 409)
    allowed = {}
    for field in report["supply_contract"]["fields"]:
        contract = field.get("field_contract") or {}
        if contract.get("import_target") and not field["exclusion_reason"]:
            allowed[contract["import_target"]] = contract.get("input_type") or field.get("expected_type")
    allowed.update({key: "string" for key in ("counterparty_id", "credit_code", "name", "counterparty_type")})
    for path, value in request.values.items():
        if path not in allowed:
            raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_PATH_INVALID", f"{path}不属于当前模型供数字段", 422)
        kind = allowed[path]
        if value is not None and (
            kind in {"number", "numeric", "integer"} and (isinstance(value, bool) or not isinstance(value, (int, float)))
            or kind == "integer" and isinstance(value, float) and not value.is_integer()
            or kind == "boolean" and not isinstance(value, bool)
            or kind in {"string", "categorical"} and not isinstance(value, str)
            or kind == "object" and not isinstance(value, dict)
            or kind == "scalar" and not isinstance(value, (str, int, float, bool))
        ):
            raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_VALUE_INVALID", f"{path}与当前模型输入类型不一致", 422)
    if not changes:
        raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_UNCHANGED", "没有实际补数变化；未提供值保留原资料", 422)
    document = SupplementDocument(
        schema_version=SCHEMA, tenant_id=principal.tenant_id, records=[merged],
        baselines={counterparty_id: SupplementBaseline(row_version=record.row_version, profile_hash=record.profile_hash)},
        patches={counterparty_id: request.values},
    ).model_dump(mode="json")
    content = json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2)
    if len(content.encode("utf-8")) > 2 * 1024 * 1024:
        raise CounterpartyError("COUNTERPARTY_SUPPLEMENT_TOO_LARGE", "合并后的完整资料超过2MB，请联系数据团队处理", 422)
    return {
        "schema_version": "counterparty-model-supplement-draft-v1", "read_only": True,
        "tenant_id": principal.tenant_id, "counterparty_id": counterparty_id,
        "model": report["assets"]["model"], "baseline": document["baselines"][counterparty_id],
        "input_comparison": report["input_comparison"], "screening_comparison": report["screening_comparison"],
        "supply_contract_hash": report["supply_contract"]["contract_hash"],
        "changes": changes, "content": content, "file_format": "json", "field_mapping": {},
        "duplicate_strategy": "update", "file_name": f"model-supplement-{counterparty_id}.json",
        "limitations": ["未提供值保留原资料；此入口不支持清空字段。", "继承资料不代表本次新验证的来源事实。", "仍需原导入预检和显式提交；预检与提交均核对画像基线。"],
    }
