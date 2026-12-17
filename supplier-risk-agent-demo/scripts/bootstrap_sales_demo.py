"""Initialize and verify an isolated development sales-demo database."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_PATH = (PROJECT_ROOT / "data" / "platform.db").resolve()
AUTO_ADMISSIONS = {"自动准入", "准入", "优先准入", "正常准入", "approve"}
REJECT_ADMISSIONS = {"禁入", "不建议准入", "拒绝", "reject"}
PRIMARY_TENANT_ID = "tenant-demo-hengxin"
ALTERNATE_TENANT_ID = "tenant-demo-alt"
PRIMARY_HEADERS = {"Authorization": "Bearer dev-integration"}
ALTERNATE_HEADERS = {"Authorization": "Bearer dev-integration-alt"}


def configure_demo_environment(database_path: str, confirmed: bool) -> Path:
    if not confirmed:
        raise RuntimeError("必须显式传入 --confirm-development-demo 才能初始化演示环境")
    target = Path(database_path).expanduser().resolve()
    if target == DEFAULT_DATABASE_PATH:
        raise RuntimeError("演示初始化禁止写入默认 data/platform.db，请使用隔离数据库")
    if not target.parent.is_dir():
        raise RuntimeError("演示数据库父目录不存在")
    if target.exists() and not target.is_file():
        raise RuntimeError("演示数据库目标必须是文件路径")

    expected = {
        "APP_ENV": "development",
        "AUTH_MODE": "dev",
        "AUTO_CREATE_SCHEMA": "false",
    }
    for key, value in expected.items():
        configured = os.getenv(key)
        if configured is not None and configured.strip().lower() != value:
            raise RuntimeError(f"{key} 已配置为非演示值，拒绝覆盖")
        os.environ[key] = value

    database_url = f"sqlite:///{target}"
    configured_url = os.getenv("DATABASE_URL")
    if configured_url and configured_url != database_url:
        raise RuntimeError("DATABASE_URL 与 --database-path 不一致，拒绝覆盖")
    os.environ["DATABASE_URL"] = database_url
    uploads = target.with_name(target.name + ".uploads")
    configured_storage = os.getenv("STORAGE_BACKEND", "local").lower()
    configured_uploads = os.getenv("LOCAL_STORAGE_PATH")
    if configured_storage != "local" or (
        configured_uploads is not None and Path(configured_uploads).expanduser().resolve() != uploads
    ) or uploads.is_symlink():
        raise RuntimeError(f"演示初始化只允许使用独立的本机附件目录：{uploads}")
    os.environ["STORAGE_BACKEND"] = "local"
    os.environ["LOCAL_STORAGE_PATH"] = str(uploads)
    return target


def run_migrations() -> str:
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    command.upgrade(config, "head")
    head = ScriptDirectory.from_config(config).get_current_head()
    if not head:
        raise RuntimeError("无法解析 Alembic head")
    return head


def seed_and_verify(expected_revision: str) -> dict:
    from sqlalchemy import func, select, text

    from backend.database import SessionLocal, validate_development_seed_configuration
    from backend.db_models import (
        CounterpartyRecord,
        DecisionPipelineDefinition,
        IndicatorDefinition,
        RuleDefinition,
        RuleSetDefinition,
        TenantRecord,
    )
    from backend.repository import DemoRepository, ModelGovernanceRepository
    from backend.sales_demo import build_sales_demo_run, build_sales_demo_value_dashboard
    from backend.tenant_registry import seed_development_tenant_registry
    from scripts.seed_counterparties import seed_development_counterparties
    from scripts.seed_indicators import seed_from_pool_json, seed_tech_health_placeholders
    from scripts.seed_rule_center import seed_all

    validate_development_seed_configuration()
    with SessionLocal() as session:
        seed_development_tenant_registry(session)
        created_counterparties = seed_development_counterparties(session)
        active_pool_count = seed_from_pool_json(session)
        draft_placeholder_count = seed_tech_health_placeholders(session)
        created_rule_assets = seed_all(session=session)

        counts = {
            "tenants": int(session.scalar(select(func.count(TenantRecord.id))) or 0),
            "counterparties": int(session.scalar(select(func.count(CounterpartyRecord.id))) or 0),
            "published_active_indicators": int(session.scalar(select(func.count(IndicatorDefinition.id)).where(
                IndicatorDefinition.status == "published", IndicatorDefinition.is_active.is_(True)
            )) or 0),
            "draft_inactive_indicators": int(session.scalar(select(func.count(IndicatorDefinition.id)).where(
                IndicatorDefinition.status == "draft", IndicatorDefinition.is_active.is_(False)
            )) or 0),
            "rules": int(session.scalar(select(func.count(RuleDefinition.id))) or 0),
            "rule_sets": int(session.scalar(select(func.count(RuleSetDefinition.id))) or 0),
            "pipelines": int(session.scalar(select(func.count(DecisionPipelineDefinition.id))) or 0),
        }
        revision = str(session.execute(text("SELECT version_num FROM alembic_version")).scalar_one())
        if revision != expected_revision:
            raise RuntimeError(f"数据库迁移版本不一致：{revision} != {expected_revision}")

        demo_repository = DemoRepository()
        model_repository = ModelGovernanceRepository(session)
        stable = build_sales_demo_run("manufacturing_supplier", "stable", demo_repository, model_repository)
        review = build_sales_demo_run("manufacturing_supplier", "review", demo_repository, model_repository)
        reject = build_sales_demo_run("manufacturing_supplier", "reject", demo_repository, model_repository)
        repeated = build_sales_demo_run("manufacturing_supplier", "stable", demo_repository, model_repository)
        dashboard = build_sales_demo_value_dashboard(demo_repository, model_repository)

    expected_counts = {
        "tenants": 3,
        "counterparties": 42,
        "published_active_indicators": 201,
        "draft_inactive_indicators": 32,
        "rules": 25,
        "rule_sets": 4,
        "pipelines": 3,
    }
    if counts != expected_counts:
        raise RuntimeError(f"演示种子数量不符合契约：{counts}")

    stable_result = stable["result"]
    review_result = review["result"]
    reject_result = reject["result"]
    metrics = dashboard["metrics"]
    checks = {
        "stable_is_automatic": stable_result["access_strategy"] in AUTO_ADMISSIONS and not stable_result["review_required"],
        "stable_is_complete": stable_result["enterprise_risk_screening"]["completeness"] >= 0.75,
        "review_requires_human": bool(review_result["review_required"]) and review_result["access_strategy"] not in REJECT_ADMISSIONS,
        "reject_is_blocked": reject_result["access_strategy"] in REJECT_ADMISSIONS,
        "fixed_replay_has_42_cases": metrics["fixed_case_count"] == 42,
        "fixed_replay_has_three_outcomes": all(metrics[key] > 0 for key in (
            "automatic_admission_rate", "manual_review_rate", "reject_rate"
        )),
        "fixed_evidence_is_repeatable": stable["evidence"] == repeated["evidence"] and stable["result"] == repeated["result"],
        "unlabeled_evidence_is_explicit": dashboard["supervised_metrics"]["status"] == "not_available",
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise RuntimeError(f"黄金路径 smoke check 失败：{', '.join(failed)}")

    tenant_api = verify_tenant_api(expected_counterparty_count=14)
    return {
        "status": "passed",
        "target": "isolated_development_demo",
        "alembic_revision": revision,
        "seeds": {
            "created_counterparties": created_counterparties,
            "active_pool_count": active_pool_count,
            "draft_placeholder_count": draft_placeholder_count,
            "created_rule_assets": created_rule_assets,
            "totals": counts,
        },
        "golden_path": {
            "checks": checks,
            "stable": _decision_summary(stable_result),
            "review": _decision_summary(review_result),
            "reject": _decision_summary(reject_result),
            "fixed_case_count": metrics["fixed_case_count"],
            "automatic_admission_rate": metrics["automatic_admission_rate"],
            "manual_review_rate": metrics["manual_review_rate"],
            "reject_rate": metrics["reject_rate"],
            "evidence_hash": dashboard["evidence"]["evidence_hash"],
            "evidence_level": dashboard["evidence_scope"]["evidence_level"],
        },
        "tenant_api": tenant_api,
        "launch_contract": {
            "backend": "APP_ENV=development AUTH_MODE=dev AUTO_CREATE_SCHEMA=false DATABASE_URL=<same sqlite URL>",
            "frontend": "VITE_AUTH_MODE=dev VITE_API_BASE_URL=/api/v1 VITE_API_PROXY_TARGET=<backend URL>",
        },
    }


def verify_tenant_api(*, expected_counterparty_count: int | None = None) -> dict:
    """Exercise auth, tenant master data, and immutable decisions through FastAPI."""
    from fastapi.testclient import TestClient

    from backend.main import app

    with TestClient(app) as client:
        principal = _response_json(
            client.get("/api/v1/auth/me", headers=PRIMARY_HEADERS),
            "主租户认证",
        )
        if principal.get("tenant_id") != PRIMARY_TENANT_ID or principal.get("client_id") != "erp-integration-sandbox":
            raise RuntimeError("主租户认证上下文不符合演示契约")

        runtime = _response_json(
            client.get("/api/v1/health/workspace", headers=PRIMARY_HEADERS),
            "运行时接线诊断",
        )
        if runtime.get("scope") != {
            "tenant_id": PRIMARY_TENANT_ID,
            "client_id": "erp-integration-sandbox",
        }:
            raise RuntimeError("运行时诊断返回的租户或客户端上下文不一致")
        if runtime.get("runtime") != {"environment": "development", "auth_mode": "dev"}:
            raise RuntimeError("运行时诊断不是显式 development/dev 环境")
        if runtime.get("status") != "ready" or not (runtime.get("database") or {}).get("at_head"):
            raise RuntimeError("运行时诊断显示数据库未迁移至当前 head")

        counterparties = _response_json(
            client.get("/api/v1/counterparties", headers=PRIMARY_HEADERS),
            "主租户客商查询",
        )
        if any(item.get("tenant_id") != PRIMARY_TENANT_ID for item in counterparties):
            raise RuntimeError("主租户客商查询返回了其他租户数据")
        if expected_counterparty_count is not None and len(counterparties) != expected_counterparty_count:
            raise RuntimeError(f"主租户客商查询未返回预期的 {expected_counterparty_count} 条演示数据")

        contract = _response_json(
            client.get("/api/v1/decisions/contract", headers=PRIMARY_HEADERS),
            "Decision API 契约查询",
        )
        if contract.get("tenant_id") != PRIMARY_TENANT_ID:
            raise RuntimeError("Decision API 契约租户上下文不一致")
        model = next((item for item in contract.get("models", []) if item.get("key") == "general"), None)
        if not model or not model.get("versions") or len(str(model.get("resolution_hash", ""))) != 64:
            raise RuntimeError("Decision API 契约缺少可解析的 general 模型")
        model_version = model["versions"][0]
        pipeline_code = model_version.get("pipeline_code") or "PIPELINE-GENERAL"
        pipeline = next(
            (item for item in contract.get("pipelines", []) if item.get("code") == pipeline_code),
            None,
        )
        if not pipeline:
            raise RuntimeError(f"Decision API 契约缺少模型绑定管线：{pipeline_code}")

        pinned_assets = {
            "model_key": "general",
            "model_version": model["active_version"],
            "pipeline_code": pipeline_code,
            "pipeline_version": pipeline["version"],
        }
        fingerprint_payload = {
            "model_resolution_hash": model["resolution_hash"],
            "model_version": model["active_version"],
            "pipeline_code": pipeline_code,
            "pipeline_version": pipeline["version"],
            "pipeline_config_hash": pipeline.get("config_hash"),
        }
        fingerprint = hashlib.sha256(
            json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:12]
        scenarios = {
            "automatic": "cp_manufacturing_supplier_001",
            "review": "cp_supplier_mid_001",
            "reject": "cp_supplier_reject_001",
        }
        decisions: dict[str, dict] = {}
        for outcome, counterparty_id in scenarios.items():
            request_id = f"DEMO-SMOKE-{outcome.upper()}-{fingerprint}"
            payload = {
                "request_id": request_id,
                "counterparty_id": counterparty_id,
                "assets": pinned_assets,
                "metadata": {
                    "source_system": "bootstrap-smoke",
                    "scenario": "supplier_admission",
                },
            }
            initial = _response_json(
                client.post("/api/v1/decisions", headers=PRIMARY_HEADERS, json=payload),
                f"{outcome} 决策执行",
            )
            repeated = _response_json(
                client.post("/api/v1/decisions", headers=PRIMARY_HEADERS, json=payload),
                f"{outcome} 决策幂等重放",
            )
            if not repeated.get("idempotent"):
                raise RuntimeError(f"{outcome} 决策重复请求未命中幂等结果")
            if initial.get("trace_id") != repeated.get("trace_id") or initial.get("evidence") != repeated.get("evidence"):
                raise RuntimeError(f"{outcome} 决策幂等重放改变了 trace 或证据")
            if initial.get("tenant_id") != PRIMARY_TENANT_ID or initial.get("counterparty_id") != counterparty_id:
                raise RuntimeError(f"{outcome} 决策响应租户或客商上下文不一致")
            if initial.get("assets", {}).get("model", {}).get("version") != model["active_version"]:
                raise RuntimeError(f"{outcome} 决策未固定契约声明的模型版本")
            if initial.get("assets", {}).get("pipeline", {}).get("version") != pipeline["version"]:
                raise RuntimeError(f"{outcome} 决策未固定契约声明的管线版本")
            decisions[outcome] = initial

        _verify_api_outcomes(decisions)
        protected_request_id = decisions["automatic"]["request_id"]
        cross_tenant = client.get(
            f"/api/v1/decisions/{protected_request_id}",
            headers=ALTERNATE_HEADERS,
        )
        if cross_tenant.status_code != 404:
            raise RuntimeError(f"跨租户决策读取未被隐藏：HTTP {cross_tenant.status_code}")
        cross_tenant_body = cross_tenant.json()
        if (cross_tenant_body.get("error") or {}).get("code") != "DECISION_NOT_FOUND":
            raise RuntimeError("跨租户决策读取未返回标准 DECISION_NOT_FOUND")

        from scripts.sales_demo_approval import prepare_approval_demo
        from scripts.sales_demo_challenger import prepare_challenger_demo
        from scripts.sales_demo_scorecard import prepare_scorecard_demo

        scorecard_demo = prepare_scorecard_demo(client, counterparties)
        challenger_demo = prepare_challenger_demo(client, counterparties, pinned_assets, scorecard_demo)
        approval_demo = prepare_approval_demo(
            client, pinned_assets, decisions["review"],
            challenger_demo["examples"][scenarios["review"]],
        )

    return {
        "status": "passed",
        "tenant_id": PRIMARY_TENANT_ID,
        "client_id": principal["client_id"],
        "counterparty_count": len(counterparties),
        "approval_demo": approval_demo,
        "scorecard_demo": scorecard_demo,
        "challenger_demo": challenger_demo,
        "runtime": runtime,
        "contract_version": contract["contract_version"],
        "model": {
            "key": model["key"],
            "version": model["active_version"],
            "resolution_hash": model["resolution_hash"],
        },
        "pipeline": {"code": pipeline_code, "version": pipeline["version"]},
        "decisions": {
            name: {
                "request_id": response["request_id"],
                "rating": response["decision"].get("rating"),
                "access_strategy": response["decision"].get("access_strategy"),
                "final_admission": response["decision"].get("final_admission"),
                "review_required": bool(response["decision"].get("review_required")),
                "evidence_hash": response["evidence"]["evidence_hash"],
                "idempotent_replay_verified": True,
            }
            for name, response in decisions.items()
        },
        "cross_tenant_read": {
            "tenant_id": ALTERNATE_TENANT_ID,
            "request_id": protected_request_id,
            "status_code": cross_tenant.status_code,
            "error_code": cross_tenant_body["error"]["code"],
        },
    }


def _response_json(response, operation: str):
    if response.status_code != 200:
        raise RuntimeError(f"{operation}失败：HTTP {response.status_code} {response.text[:500]}")
    return response.json()


def _verify_api_outcomes(decisions: dict[str, dict]) -> None:
    automatic = decisions["automatic"]["decision"]
    review = decisions["review"]["decision"]
    reject = decisions["reject"]["decision"]
    checks = {
        "automatic": automatic.get("access_strategy") in AUTO_ADMISSIONS and not automatic.get("review_required"),
        "review": bool(review.get("review_required")) and review.get("access_strategy") not in REJECT_ADMISSIONS,
        "reject": reject.get("access_strategy") in REJECT_ADMISSIONS,
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise RuntimeError(f"Decision API 三类结果不符合演示契约：{', '.join(failed)}")


def _decision_summary(result: dict) -> dict:
    return {
        "rating": result.get("rating"),
        "access_strategy": result.get("access_strategy"),
        "review_required": bool(result.get("review_required")),
        "completeness": (result.get("enterprise_risk_screening") or {}).get("completeness"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化并验证隔离的市场化演示数据库")
    parser.add_argument("--database-path", required=True, help="隔离 SQLite 数据库文件路径")
    parser.add_argument(
        "--confirm-development-demo",
        action="store_true",
        help="确认仅创建 development/dev 演示环境",
    )
    args = parser.parse_args()
    target = configure_demo_environment(args.database_path, args.confirm_development_demo)
    revision = run_migrations()
    result = seed_and_verify(revision)
    result["database_path"] = str(target)
    result["local_storage_path"] = os.environ["LOCAL_STORAGE_PATH"]
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
