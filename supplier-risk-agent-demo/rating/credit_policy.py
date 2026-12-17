"""Credit approval vocabulary and monitoring intervals shared by domain users."""
from __future__ import annotations


DECISION_RANK = {"通过": 0, "有条件通过": 1, "拒绝": 2}
STRATEGY_RANK = {
    "自动准入": 0, "优先准入": 0,
    "准入": 1, "正常准入": 1, "标准准入": 1,
    "限制准入": 2, "审慎准入": 3, "人工复核": 4,
    "禁入": 5, "不建议准入": 5,
}
MONITORING_RANK = {"年度": 0, "半年": 1, "半年度": 1, "季度": 2, "月度": 3, "周度": 4, "实时监控": 5}
REVIEW_INTERVAL_DAYS = {"实时监控": 1, "周度": 7, "月度": 30, "季度": 90, "半年": 180, "半年度": 180, "年度": 365}


def validate_final_strategy_values(payload: dict) -> None:
    for field, label, choices in (
        ("decision", "审批结论", DECISION_RANK),
        ("access_strategy", "准入策略", STRATEGY_RANK),
        ("monitoring_frequency", "监控频率", MONITORING_RANK),
    ):
        if field in payload:
            value = payload[field]
            if not isinstance(value, str) or value not in choices:
                raise ValueError(f"{label}必须从支持的选项中选择：{'、'.join(choices)}")
