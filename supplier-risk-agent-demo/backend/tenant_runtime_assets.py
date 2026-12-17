"""Resolve executable model assets through the tenant catalog and freeze evidence."""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select

from backend.db_models import ModelReleaseRecord, TenantAssetBindingRecord
from backend.db_models import IndicatorDefinition
from backend.model_risk_policy_repository import ModelRiskPolicyError, ModelRiskPolicyRepository
from backend.repository import DemoRepository, _materialize_model_runtime_defaults, content_hash
from backend.tenant_asset_repository import TenantAssetError, TenantAssetRepository
from rating.model_weight_validation import model_weight_failure, validate_model_weights
from rating.model_threshold_validation import model_threshold_failure, validate_model_thresholds


class TenantRuntimeAssetResolver:
    """Build one executable asset graph using the catalog's resolution priority."""

    def __init__(self, repository: TenantAssetRepository, demo_repository: DemoRepository) -> None:
        self.repository = repository
        self.demo_repository = demo_repository

    def candidate_model_keys(self, tenant_id: str) -> list[str]:
        keys = {str(item["key"]).strip() for item in self.demo_repository.list_templates()}
        keys.update(self.repository.session.scalars(select(ModelReleaseRecord.template_key).distinct()).all())
        keys.update(self.repository.session.scalars(select(TenantAssetBindingRecord.asset_code).where(
            TenantAssetBindingRecord.tenant_id == tenant_id,
            TenantAssetBindingRecord.asset_type == "model",
        )).all())
        return sorted(keys)

    def analysis_catalog(self, tenant_id: str) -> dict:
        items = []
        for key in self.candidate_model_keys(tenant_id):
            try:
                assets = self.resolve_rating(tenant_id, key)
            except TenantAssetError as exc:
                # Failure details may contain configuration values; only emit
                # the stable code and candidate identity already in this scope.
                items.append({"key": key, "name": key, "version": None,
                    "source_scope": None, "status": "unavailable", "reason_code": exc.code,
                    "analysis_available": False})
                continue
            model = assets["model"]
            degraded = assets.get("degraded_reason")
            items.append({"key": key, "name": model["config"].get("name", key),
                "version": model["version"], "source_scope": model["source_scope"],
                "status": "degraded" if degraded else "available", "reason_code": degraded,
                "analysis_available": True})
        return {"tenant_id": tenant_id, "input_checked": False, "items": items}

    def resolve_model(self, tenant_id: str, model_key: str, version: str | None = None, allow_historical: bool = False) -> dict:
        try:
            model = self.repository.resolve(tenant_id, "model", model_key, requested_version=version, allow_historical=allow_historical)
        except TenantAssetError as exc:
            if exc.code not in {"ASSET_NOT_FOUND", "ASSET_VERSION_NOT_FOUND"}:
                raise
            fallback = self.demo_repository.get_template(model_key)
            if fallback is None or (version is not None and str(fallback.get("version")) != str(version)):
                raise
            fallback = _materialize_model_runtime_defaults(fallback)
            model = self.repository._resolution(
                tenant_id=tenant_id,
                asset_type="model",
                asset_code=model_key,
                asset_name=str(fallback.get("name") or model_key),
                source_scope="implicit_platform_default",
                asset_id=str(uuid5(NAMESPACE_URL, f"hengxin:model:{model_key}:{fallback['version']}")),
                version=str(fallback["version"]),
                config_hash=content_hash(fallback),
                config=fallback,
                binding_id=None,
                override_id=None,
            )
        config = _materialize_model_runtime_defaults(deepcopy(model["config"]))
        config["version"] = model["version"]
        self._assert_model_configuration(config)
        if not allow_historical:
            self._assert_in_service_model_risk(tenant_id, model)
        scorecard = None
        configured_binding = config.get("scorecard_binding")
        if isinstance(configured_binding, dict) and configured_binding.get("code"):
            resolved = self._resolve_bound_scorecard(tenant_id, configured_binding)
            scorecard_config = deepcopy(resolved["config"])
            scorecard = self.runtime_asset(resolved, scorecard_config)
            config["scorecard_binding"] = {
                "scorecard_asset_id": resolved["asset_id"],
                "code": resolved["asset_code"],
                "version": resolved["version"],
                "config_hash": resolved["config_hash"],
                "config": scorecard_config,
                "source_scope": resolved["source_scope"],
                "binding_id": resolved.get("binding_id"),
                "override_id": resolved.get("override_id"),
                "resolution_hash": resolved["resolution_hash"],
            }
        self._assert_scorecard_configuration(config)
        return {
            **self.runtime_asset(model, config),
            "key": model["asset_code"],
            "config": config,
            "runtime_config_hash": content_hash(config),
            "scorecard": scorecard,
        }

    def _assert_in_service_model_risk(self, tenant_id: str, model: dict) -> None:
        """Block tenant runtime use only when a tenant policy governs this active release."""
        if model.get("source_scope") not in {"platform", "platform_pinned", "platform_inherited", "implicit_platform_default", "platform_execution_pin"}:
            return
        release = self.repository.session.scalar(select(ModelReleaseRecord).where(
            ModelReleaseRecord.id == model.get("asset_id"),
            ModelReleaseRecord.is_active.is_(True),
        ))
        if release is None or not release.source_change_id:
            return
        governance = ModelRiskPolicyRepository(self.repository.session)
        if governance.current_catalog(tenant_id)["source"] != "tenant_policy":
            return
        try:
            governance.in_service_release_status(tenant_id, release.id, required=True)
        except ModelRiskPolicyError as exc:
            raise TenantAssetError("MODEL_RISK_REACCEPTANCE_REQUIRED", exc.message, 409, {
                "tenant_id": tenant_id, "model_release_id": release.id,
            }) from exc

    def resolve_graph(
        self,
        tenant_id: str,
        model_key: str,
        model_version: str | None = None,
        pipeline_code: str | None = None,
        pipeline_version: int | str | None = None,
        rule_set_versions: dict[str, int | str] | None = None,
        rule_versions: dict[str, int | str] | None = None,
        allow_historical: bool = False,
    ) -> dict:
        model = self.resolve_model(tenant_id, model_key, model_version, allow_historical=allow_historical)
        return self._resolve_dependencies(
            tenant_id,
            model,
            pipeline_code=pipeline_code,
            pipeline_version=pipeline_version,
            rule_set_versions=rule_set_versions,
            rule_versions=rule_versions,
            allow_historical=allow_historical,
        )

    def resolve_config_graph(
        self,
        tenant_id: str,
        model_key: str,
        model_config: dict,
        model_version: str,
        *,
        source_scope: str,
        asset_id: str,
        pipeline_code: str | None = None,
        pipeline_version: int | str | None = None,
        allow_historical: bool = False,
    ) -> dict:
        """Resolve governed candidate dependencies without publishing the model first."""
        config = _materialize_model_runtime_defaults(deepcopy(model_config))
        config["version"] = model_version
        self._assert_model_configuration(config)
        scorecard = None
        configured_binding = config.get("scorecard_binding")
        if isinstance(configured_binding, dict) and configured_binding.get("code"):
            resolved = self._resolve_bound_scorecard(tenant_id, configured_binding)
            scorecard_config = deepcopy(resolved["config"])
            scorecard = self.runtime_asset(resolved, scorecard_config)
            config["scorecard_binding"] = {
                "scorecard_asset_id": resolved["asset_id"],
                "code": resolved["asset_code"],
                "version": resolved["version"],
                "config_hash": resolved["config_hash"],
                "config": scorecard_config,
                "source_scope": resolved["source_scope"],
                "binding_id": resolved.get("binding_id"),
                "override_id": resolved.get("override_id"),
                "resolution_hash": resolved["resolution_hash"],
            }
        self._assert_scorecard_configuration(config)
        config_hash = content_hash(model_config)
        model = {
            "asset_type": "model",
            "key": model_key,
            "code": model_key,
            "version": model_version,
            "config_hash": config_hash,
            "runtime_config_hash": content_hash(config),
            "source_scope": source_scope,
            "asset_id": asset_id,
            "binding_id": None,
            "override_id": None,
            "config": config,
            "definition": config,
            "scorecard": scorecard,
        }
        model["resolution_hash"] = content_hash({
            "tenant_id": tenant_id,
            "asset_type": "model",
            "asset_code": model_key,
            "asset_id": asset_id,
            "version": model_version,
            "config_hash": config_hash,
            "runtime_config_hash": model["runtime_config_hash"],
            "source_scope": source_scope,
            "scorecard_resolution_hash": (scorecard or {}).get("resolution_hash"),
        })
        resolved_pipeline_code = str(
            pipeline_code or config.get("decision_pipeline_code") or ""
        ).strip().upper()
        if not resolved_pipeline_code or resolved_pipeline_code == "LEGACY-SCORECARD":
            payload = {
                "model": model,
                "scorecard": scorecard,
                "pipeline": None,
                "rule_sets": [],
                "rules": [],
                "degraded_reason": "legacy_runtime_assets_unavailable",
            }
            payload["resolution_hash"] = content_hash({
                "model": model["resolution_hash"],
                "scorecard": (scorecard or {}).get("resolution_hash"),
                "pipeline": None,
            })
            return payload
        return self._resolve_dependencies(
            tenant_id,
            model,
            pipeline_code=pipeline_code,
            pipeline_version=pipeline_version,
            allow_historical=allow_historical,
        )

    def _resolve_dependencies(
        self,
        tenant_id: str,
        model: dict,
        *,
        pipeline_code: str | None = None,
        pipeline_version: int | str | None = None,
        rule_set_versions: dict[str, int | str] | None = None,
        rule_versions: dict[str, int | str] | None = None,
        allow_historical: bool = False,
    ) -> dict:
        config = deepcopy(model["config"])
        resolved_pipeline_code = str(pipeline_code or config.get("decision_pipeline_code") or "").strip().upper()
        if not resolved_pipeline_code or resolved_pipeline_code == "LEGACY-SCORECARD":
            raise TenantAssetError("ASSET_VERSION_NOT_FOUND", "模型未配置可执行决策管线", 404)
        pipeline = self.repository.resolve(
            tenant_id,
            "pipeline",
            resolved_pipeline_code,
            requested_version=str(pipeline_version) if pipeline_version is not None else None,
            allow_historical=allow_historical,
        )
        pipeline_config = deepcopy(pipeline["config"])
        stages = pipeline_config.get("stages_json") or []
        requested_rule_sets = {str(k).strip().upper(): v for k, v in (rule_set_versions or {}).items()}
        requested_rules = {str(k).strip().upper(): v for k, v in (rule_versions or {}).items()}
        rule_set_codes = [
            str(stage.get("rule_set_code")).strip().upper()
            for stage in stages
            if isinstance(stage, dict) and stage.get("rule_set_code")
        ]
        unused_rule_sets = sorted(set(requested_rule_sets) - set(rule_set_codes))
        if unused_rule_sets:
            raise TenantAssetError("DECISION_INPUT_INVALID", "规则集版本覆盖不属于所选管线", 422, {"unused_rule_set_codes": unused_rule_sets})

        rule_sets: list[dict] = []
        rule_codes: list[str] = []
        for code in rule_set_codes:
            resolved = self.repository.resolve(
                tenant_id,
                "rule_set",
                code,
                requested_version=str(requested_rule_sets[code]) if code in requested_rule_sets else None,
                allow_historical=allow_historical,
            )
            definition = deepcopy(resolved["config"])
            rule_sets.append(self.runtime_asset(resolved, definition))
            rule_codes.extend(str(item).strip().upper() for item in definition.get("rule_codes", []))

        ordered_rule_codes = list(dict.fromkeys(rule_codes))
        unused_rules = sorted(set(requested_rules) - set(ordered_rule_codes))
        if unused_rules:
            raise TenantAssetError("DECISION_INPUT_INVALID", "规则版本覆盖不属于所选规则集", 422, {"unused_rule_codes": unused_rules})

        rules: list[dict] = []
        for code in ordered_rule_codes:
            resolved = self.repository.resolve(
                tenant_id,
                "rule",
                code,
                requested_version=str(requested_rules[code]) if code in requested_rules else None,
                allow_historical=allow_historical,
            )
            rules.append(self.runtime_asset(resolved, deepcopy(resolved["config"])))

        indicators = self.resolve_screening_indicators(tenant_id, config, pipeline_config)
        graph = {
            "model": model,
            "scorecard": deepcopy(model.get("scorecard")),
            "pipeline": {
                **self.runtime_asset(pipeline, pipeline_config),
                "code": pipeline["asset_code"],
                "definition": pipeline_config,
            },
            "rule_sets": rule_sets,
            "rules": rules,
            "indicators": indicators,
            "screening_snapshot_version": "tenant-screening-indicators-v1",
            "screening_snapshot_hash": content_hash(indicators),
            "resolution_hash": self._graph_hash(model, pipeline, rule_sets, rules, indicators),
        }
        return graph

    def resolve_screening_indicators(self, tenant_id: str, config: dict, pipeline: dict) -> list[dict]:
        if not any(stage.get("stage_type") == "risk_screening" for stage in pipeline.get("stages_json", [])):
            return []
        from rating.indicator_evaluator import select_model_indicators, topological_sort, IndicatorDependencyError
        from rating.indicator_definition_validation import validate_screening_indicator

        # Resolve through the tenant catalog before selection, so suspended,
        # unentitled or overridden definitions cannot be executed globally.
        codes = self.repository.session.scalars(select(IndicatorDefinition.code).where(
            IndicatorDefinition.is_active.is_(True), IndicatorDefinition.status == "published",
        ).order_by(IndicatorDefinition.category, IndicatorDefinition.code)).all()
        configured = config.get("indicator_selection")
        if not (isinstance(configured, list) and configured) and (config.get("scorecard_type") or config.get("industry_template")):
            from rating.enterprise_indicator_pool import get_model_indicator_selection
            configured = get_model_indicator_selection(config)
        if isinstance(configured, list) and configured:
            codes = [str(item["indicator_id"]) for item in configured if item.get("enabled", True)]
        resolved_assets = []
        definitions = []
        for code in codes:
            try:
                resolved = self.repository.resolve(tenant_id, "indicator", code)
            except TenantAssetError as exc:
                if exc.code in {"ASSET_NOT_FOUND", "ASSET_VERSION_NOT_FOUND"}:
                    raise TenantAssetError("ASSET_DEPENDENCY_INVALID", "风险筛查指标目录缺失，不能降级到活动指标池", 409, {"indicator_code": code}) from exc
                raise
            definition = deepcopy(resolved["config"])
            validation = validate_screening_indicator(definition)
            if not validation["valid"]:
                raise TenantAssetError("ASSET_DEPENDENCY_INVALID", "筛查指标配置无效：" + "；".join(validation["errors"]), 409, {"indicator_code": code, "validation": validation})
            resolved_assets.append(self.runtime_asset(resolved, definition))
            definitions.append(self.indicator_definition(definition))
        selected = select_model_indicators(definitions, config)
        if not selected:
            raise TenantAssetError("ASSET_DEPENDENCY_INVALID", "风险筛查没有可执行指标定义", 409)
        try:
            topological_sort(selected)
        except IndicatorDependencyError as exc:
            raise TenantAssetError("ASSET_DEPENDENCY_INVALID", str(exc), 409) from exc
        weights = {item.code: float(item.default_weight) for item in selected}
        return [{**item, "effective_weight": weights[item["code"]]} for item in resolved_assets if item["code"] in weights]

    def resolve_rating(self, tenant_id: str, model_key: str, model_version: str | None = None, allow_historical: bool = False) -> dict:
        model = self.resolve_model(tenant_id, model_key, model_version, allow_historical=allow_historical)
        pipeline_code = str(model["config"].get("decision_pipeline_code") or "").strip().upper()
        if pipeline_code and pipeline_code != "LEGACY-SCORECARD":
            try:
                return self.resolve_graph(tenant_id, model_key, model_version=model_version, allow_historical=allow_historical)
            except TenantAssetError as exc:
                if model["source_scope"] not in {"implicit_platform_default", "platform_execution_pin"} or exc.code != "ASSET_NOT_FOUND":
                    raise
        payload = {
            "model": model,
            "scorecard": deepcopy(model.get("scorecard")),
            "pipeline": None,
            "rule_sets": [],
            "rules": [],
            "degraded_reason": "legacy_runtime_assets_unavailable" if pipeline_code else None,
        }
        payload["resolution_hash"] = content_hash({
            "model": model["resolution_hash"],
            "scorecard": (model.get("scorecard") or {}).get("resolution_hash"),
            "pipeline": None,
        })
        return payload

    def resolve_routed_rating(
        self, tenant_id: str, model_key: str, routing_key: str, channel: str, request_ref: str,
    ) -> dict:
        from backend.tenant_rollout_repository import TenantRolloutRepository

        routed = TenantRolloutRepository(self.repository.session, self.demo_repository).route(
            tenant_id, model_key, routing_key, channel, request_ref,
        )
        return routed if routed is not None else self.resolve_rating(tenant_id, model_key)

    def resolve_routed_graph(
        self, tenant_id: str, model_key: str, routing_key: str, channel: str, request_ref: str,
        *, model_version: str | None = None, pipeline_code: str | None = None,
        pipeline_version: int | str | None = None, rule_set_versions: dict[str, int | str] | None = None,
        rule_versions: dict[str, int | str] | None = None,
    ) -> dict:
        from backend.tenant_rollout_repository import TenantRolloutRepository

        explicit = any((model_version is not None, pipeline_version is not None, rule_set_versions, rule_versions))
        routed = TenantRolloutRepository(self.repository.session, self.demo_repository).route(
            tenant_id, model_key, routing_key, channel, request_ref, explicit_selection=bool(explicit),
            requested_pipeline_code=pipeline_code,
        )
        if routed is not None:
            return routed
        return self.resolve_graph(
            tenant_id, model_key, model_version=model_version, pipeline_code=pipeline_code,
            pipeline_version=pipeline_version, rule_set_versions=rule_set_versions, rule_versions=rule_versions,
        )

    def complete_route(self, assets: dict, result: dict | None, elapsed_ms: int, error_code: str | None = None) -> dict | None:
        from backend.tenant_rollout_repository import TenantRolloutRepository

        return TenantRolloutRepository(self.repository.session, self.demo_repository).complete_route(
            assets, result, elapsed_ms, error_code,
        )

    @staticmethod
    def execute_rating(counterparty: dict, assets: dict) -> dict:
        pipeline = assets.get("pipeline")
        config = deepcopy(assets["model"]["config"])
        invalid = model_weight_failure(counterparty, config) or model_threshold_failure(counterparty, config)
        if invalid:
            return invalid
        if pipeline is None:
            from rating.scorecard import rate_counterparty

            return rate_counterparty(counterparty, config)
        from rating.decision_pipeline import run_decision_pipeline_sandbox
        from rating.scorecard import _decorate_pipeline_result

        runtime = TenantRuntimeAssetResolver.pipeline_context(counterparty, assets)
        result = run_decision_pipeline_sandbox(
            TenantRuntimeAssetResolver.execution_definition(pipeline),
            {item["code"]: TenantRuntimeAssetResolver.execution_definition(item) for item in assets["rule_sets"]},
            {item["code"]: TenantRuntimeAssetResolver.execution_definition(item) for item in assets["rules"]},
            runtime,
        )
        if result is None:
            raise TenantAssetError("ASSET_DEPENDENCY_INVALID", "租户解析后的决策管线依赖无法执行", 409)
        return _decorate_pipeline_result(result, runtime)

    @staticmethod
    def _assert_model_configuration(config: dict) -> None:
        for validator, code in ((validate_model_weights, "MODEL_WEIGHTS_INVALID"),
                                (validate_model_thresholds, "MODEL_THRESHOLDS_INVALID")):
            valid, error = validator(config)
            if not valid:
                raise TenantAssetError(code, error, 422)

    def _resolve_bound_scorecard(self, tenant_id: str, binding: dict) -> dict:
        # A published model's approved dependency is an immutable version, not
        # an implicit subscription to the next active scorecard. resolve still
        # checks entitlements and suspended bindings before execution pins.
        if binding.get("version") is None:
            raise TenantAssetError("SCORECARD_CONFIG_INVALID", "模型绑定缺少评分卡版本，须重新绑定并复核", 422)
        resolved = self.repository.resolve(
            tenant_id, "scorecard", str(binding["code"]),
            requested_version=str(binding["version"]), allow_historical=True,
        )
        self._assert_scorecard_configuration({"scorecard_binding": {
            "scorecard_asset_id": resolved["asset_id"], "code": resolved["asset_code"],
            "version": resolved["version"], "config_hash": resolved["config_hash"], "config": resolved["config"],
        }})
        if (resolved["config_hash"] != binding.get("config_hash")
                or resolved["asset_id"] != binding.get("scorecard_asset_id")):
            raise TenantAssetError("ASSET_INTEGRITY_FAILED", "评分卡依赖与模型冻结绑定不一致，须重新绑定并复核模型", 409)
        return resolved

    @staticmethod
    def _assert_scorecard_configuration(config: dict) -> None:
        from rating.governed_scorecard import validate_scorecard_binding
        errors = validate_scorecard_binding(config.get("scorecard_binding"))
        if errors:
            raise TenantAssetError("SCORECARD_CONFIG_INVALID", "；".join(errors), 422)

    @staticmethod
    def pipeline_context(counterparty: dict, assets: dict) -> dict:
        runtime = {"counterparty": deepcopy(counterparty), "config": deepcopy(assets["model"]["config"])}
        pipeline = assets.get("pipeline")
        screening = pipeline and any(stage.get("stage_type") == "risk_screening" for stage in pipeline["definition"].get("stages_json", []))
        if screening:
            if assets.get("screening_snapshot_version") != "tenant-screening-indicators-v1" or not assets.get("indicators"):
                raise TenantAssetError("ASSET_SNAPSHOT_INCOMPLETE", "历史资产快照未冻结筛查指标，请重新解析或重新提交任务", 409)
            if not assets.get("screening_snapshot_hash"):
                raise TenantAssetError("ASSET_SNAPSHOT_INCOMPLETE", "历史筛查快照缺少完整性证据，请重新解析或重新提交任务", 409)
            if content_hash(assets["indicators"]) != assets["screening_snapshot_hash"]:
                raise TenantAssetError("ASSET_INTEGRITY_FAILED", "筛查指标定义或有效权重快照哈希不一致", 409)
            definitions = []
            for item in assets["indicators"]:
                if content_hash(item["definition"]) != item["config_hash"]:
                    raise TenantAssetError("ASSET_INTEGRITY_FAILED", "筛查指标快照哈希不一致", 409)
                definitions.append(TenantRuntimeAssetResolver.indicator_definition(TenantRuntimeAssetResolver.execution_definition(item)))
            runtime["indicator_definitions"] = definitions
            runtime["indicator_selection"] = [{"indicator_id": item["code"], "weight": item["effective_weight"], "enabled": True} for item in assets["indicators"]]
            runtime["screening_snapshot_hash"] = assets["screening_snapshot_hash"]
        return runtime

    @staticmethod
    def execution_definition(asset: dict) -> dict:
        """Project resolved identity without rewriting frozen configuration/hash.

        A tenant override may retain its platform base's version inside JSON;
        runtime evidence must identify the resolved override instead.
        """
        version = asset["version"]
        if str(version).isdigit():
            version = int(version)
        return {**deepcopy(asset["definition"]), "code": asset["code"], "version": version}

    @staticmethod
    def indicator_definition(definition: dict) -> SimpleNamespace:
        """Apply declared evaluator defaults without changing the frozen JSON/hash."""
        return SimpleNamespace(**deepcopy({
            "field_path": None, "expression": None, "dependencies": None,
            "max_score": 3, "default_weight": 1, "seed_source": None,
            **definition,
        }))

    @staticmethod
    def public_asset(item: dict | None) -> dict | None:
        if item is None:
            return None
        result = {
            key: deepcopy(item.get(key))
            for key in (
                "asset_type", "key", "code", "version", "config_hash", "runtime_config_hash",
                "source_scope", "asset_id", "binding_id", "override_id", "resolution_hash", "effective_weight",
            )
            if item.get(key) is not None
        }
        if item.get("asset_type") != "model" and str(result.get("version", "")).isdigit():
            result["version"] = int(result["version"])
        return result

    @staticmethod
    def public_snapshot(assets: dict) -> dict:
        public = TenantRuntimeAssetResolver.public_asset

        result = {
            "model": public(assets["model"]),
            "scorecard": public(assets.get("scorecard")),
            "pipeline": public(assets.get("pipeline")),
            "rule_sets": [public(item) for item in assets.get("rule_sets", [])],
            "rules": [public(item) for item in assets.get("rules", [])],
            "indicators": [public(item) for item in assets.get("indicators", [])],
            "screening_snapshot_version": assets.get("screening_snapshot_version"),
            "screening_snapshot_hash": assets.get("screening_snapshot_hash"),
            "resolution_hash": assets.get("resolution_hash"),
            "degraded_reason": assets.get("degraded_reason"),
        }
        if assets.get("routing"):
            result["routing"] = deepcopy(assets["routing"])
        return result

    @staticmethod
    def runtime_asset(resolved: dict, config: dict) -> dict:
        return {
            "asset_type": resolved["asset_type"],
            "code": resolved["asset_code"],
            "version": resolved["version"],
            "config_hash": resolved["config_hash"],
            "source_scope": resolved["source_scope"],
            "asset_id": resolved["asset_id"],
            "binding_id": resolved.get("binding_id"),
            "override_id": resolved.get("override_id"),
            "resolution_hash": resolved["resolution_hash"],
            "config": config,
            "definition": config,
        }

    @staticmethod
    def _graph_hash(model: dict, pipeline: dict, rule_sets: list[dict], rules: list[dict], indicators: list[dict] | None = None) -> str:
        return content_hash({
            "model": model["resolution_hash"],
            "scorecard": (model.get("scorecard") or {}).get("resolution_hash"),
            "pipeline": pipeline["resolution_hash"],
            "rule_sets": [item["resolution_hash"] for item in rule_sets],
            "rules": [item["resolution_hash"] for item in rules],
            "indicators": [item["resolution_hash"] for item in indicators or []],
            "screening_weights": [{"code": item["code"], "weight": item["effective_weight"]} for item in indicators or []],
        })
