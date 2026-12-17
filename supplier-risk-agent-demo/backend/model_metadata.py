"""Public model metadata shared by platform governance and tenant analysis."""
from copy import deepcopy

from rating.enterprise_indicator_pool import build_model_indicator_details
from rating.model_impact import get_editable_indicators
from rating.model_threshold_validation import describe_model_thresholds
from rating.model_weight_validation import describe_scoring_method
from rating.risk_screening_policy import get_risk_screening_policy


def model_metadata(key: str, config: dict) -> dict:
    return {
        "key": key, "name": config["name"], "version": config["version"],
        "status": config.get("status", "active"),
        "industry_template": config.get("industry_template", key),
        "weights": config.get("weights", {}),
        "scoring_method": describe_scoring_method(config),
        "native_scoring_method": describe_scoring_method(config, without_binding=True),
        "thresholds": config.get("thresholds", {}),
        "threshold_definitions": describe_model_thresholds(config, without_binding=True),
        "strong_rules": config.get("strong_rules", []),
        "strategy_mapping": config.get("strategy_mapping", []),
        "editable_indicators": get_editable_indicators(config),
        "indicator_selection": build_model_indicator_details(config),
        "risk_screening_policy": get_risk_screening_policy(config),
        "scorecard_binding": deepcopy(config.get("scorecard_binding")),
        "change_reason": config.get("change_reason", "继承基础模型配置"),
    }
