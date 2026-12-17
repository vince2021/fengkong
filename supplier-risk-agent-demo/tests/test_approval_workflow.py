from __future__ import annotations

import unittest
from copy import deepcopy
from decimal import Decimal
from datetime import datetime, timedelta

from backend.document_policy import document_type_satisfied, missing_document_types
from rating.approval_workflow import WORKFLOW_STAGES, advance_approval_case, build_workflow_progress, create_approval_case
from rating.credit_inputs import MAX_CREDIT_AMOUNT, credit_amount


class ApprovalWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.counterparty = {"id": "CP-001", "name": "测试企业"}

    def test_builds_complete_sequential_workflow(self) -> None:
        case = create_approval_case(self.counterparty)
        self.assertEqual(len(WORKFLOW_STAGES), 8)
        self.assertEqual(case["current_stage"], "registration")
        case = advance_approval_case(case, {"registered_name": "测试企业", "unified_social_credit_code": "914400001", "contact_name": "张三"}, "客户经理")
        self.assertEqual(case["current_stage"], "document_upload")
        self.assertEqual(build_workflow_progress(case)[0]["状态"], "已完成")

    def test_new_events_are_utc_and_legacy_entries_are_preserved(self) -> None:
        case = create_approval_case(self.counterparty)
        legacy = {"处理时间": "2026-11-06 10:46:20", "处理结果": "历史原值"}
        case["timeline"].append(deepcopy(legacy))
        updated = advance_approval_case(case, {"registered_name": "测试企业", "unified_social_credit_code": "914400001", "contact_name": "张三"}, "客户经理")
        self.assertEqual(updated["timeline"][0], legacy)
        self.assertEqual(datetime.fromisoformat(updated["timeline"][-1]["处理时间"]).utcoffset(), timedelta(0))
        self.assertEqual(case["timeline"], [legacy])

    def test_rejects_incomplete_documents(self) -> None:
        case = create_approval_case(self.counterparty)
        case = advance_approval_case(case, {"registered_name": "测试企业", "unified_social_credit_code": "914400001", "contact_name": "张三"}, "客户经理")
        with self.assertRaises(ValueError):
            advance_approval_case(case, {"documents": ["营业执照"]}, "客户")

    def test_supplement_gate_accepts_catalog_financial_and_contract_equivalents(self) -> None:
        verified = {"营业执照", "近三年审计报告", "征信授权书", "主要业务合同"}

        self.assertTrue(document_type_satisfied("财务报表", verified))
        self.assertTrue(document_type_satisfied("业务合同", verified))
        self.assertEqual(
            missing_document_types({"营业执照", "财务报表", "征信授权书", "业务合同"}, verified),
            [],
        )

    def test_rejects_invalid_credit_amounts_before_advancing(self) -> None:
        stages = {
            "approval_submit": ("requested_limit", {"business_type": "赊销", "requested_limit": 100000, "requested_term_days": 30}),
            "credit_proposal": ("suggested_limit", {"suggested_limit": 100000, "suggested_payment_term_days": 30}),
            "final_strategy": ("approved_limit", {"decision": "通过", "access_strategy": "准入", "monitoring_frequency": "月度", "approved_limit": 100000}),
        }
        for stage, (field, valid) in stages.items():
            for value in (True, "100000", -1, 1e20, float("nan"), float("inf")):
                with self.subTest(stage=stage, value=repr(value)):
                    case = create_approval_case(self.counterparty)
                    case["current_stage"] = stage
                    original = deepcopy(case)
                    with self.assertRaises(ValueError):
                        advance_approval_case(case, {**valid, field: value}, "测试人员")
                    self.assertEqual(case, original)

    def test_rejects_fractional_boolean_and_nonfinite_credit_days(self) -> None:
        stages = [
            ("approval_submit", "requested_term_days", {"business_type": "赊销", "requested_limit": 100000, "requested_term_days": 30}),
            ("credit_proposal", "suggested_payment_term_days", {"suggested_limit": 100000, "suggested_payment_term_days": 30}),
            ("final_strategy", "approved_payment_term_days", {"decision": "通过", "access_strategy": "准入", "monitoring_frequency": "月度", "approved_limit": 100000}),
            ("final_strategy", "facility_validity_days", {"decision": "通过", "access_strategy": "准入", "monitoring_frequency": "月度", "approved_limit": 100000}),
        ]
        for stage, field, valid in stages:
            for value in (True, 30.5, "30", float("nan"), float("inf"), -1, 10000):
                with self.subTest(stage=stage, field=field, value=repr(value)):
                    case = create_approval_case(self.counterparty)
                    case["current_stage"] = stage
                    original = deepcopy(case)
                    with self.assertRaises(ValueError):
                        advance_approval_case(case, {**valid, field: value}, "测试人员")
                    self.assertEqual(case, original)

    def test_accepts_cash_terms_day_boundaries_and_rejected_zero_proposals(self) -> None:
        for stage, payload in (
            ("approval_submit", {"business_type": "赊销", "requested_limit": 100000, "requested_term_days": 0}),
            ("approval_submit", {"business_type": "赊销", "requested_limit": 100000, "requested_term_days": 365}),
            ("credit_proposal", {"suggested_limit": 0, "suggested_payment_term_days": 0}),
            ("final_strategy", {"decision": "拒绝", "access_strategy": "禁入", "monitoring_frequency": "月度", "approved_limit": 0, "approved_payment_term_days": 0}),
            ("final_strategy", {"decision": "通过", "access_strategy": "准入", "monitoring_frequency": "月度", "approved_limit": 100000, "approved_payment_term_days": 365, "facility_validity_days": 30}),
            ("final_strategy", {"decision": "通过", "access_strategy": "准入", "monitoring_frequency": "月度", "approved_limit": 100000, "approved_payment_term_days": 0, "facility_validity_days": 1825}),
            ("final_strategy", {"decision": "通过", "access_strategy": "准入", "monitoring_frequency": "月度"}),
        ):
            with self.subTest(stage=stage, payload=payload):
                case = create_approval_case(self.counterparty)
                case["current_stage"] = stage
                updated = advance_approval_case(case, payload, "测试人员")
                self.assertEqual(updated["data"][stage], payload)

    def test_money_rounding_and_database_ceiling(self) -> None:
        self.assertEqual(credit_amount(1.005, "交易金额"), Decimal("1.01"))
        self.assertEqual(credit_amount(0.005, "交易金额"), Decimal("0.01"))
        self.assertEqual(credit_amount(MAX_CREDIT_AMOUNT, "授信额度"), MAX_CREDIT_AMOUNT)
        for value in (0.004, MAX_CREDIT_AMOUNT + Decimal("0.01")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                credit_amount(value, "授信额度")

    def test_final_strategy_rejects_unknown_or_nonscalar_enumerations(self) -> None:
        valid = {"decision": "通过", "access_strategy": "准入", "monitoring_frequency": "月度", "approved_limit": 100000}
        for field in ("decision", "access_strategy", "monitoring_frequency"):
            for value in ("未知选项", True, ["通过"], {"value": "月度"}):
                with self.subTest(field=field, value=value):
                    case = create_approval_case(self.counterparty)
                    case["current_stage"] = "final_strategy"
                    original = deepcopy(case)
                    with self.assertRaises(ValueError):
                        advance_approval_case(case, {**valid, field: value}, "测试人员")
                    self.assertEqual(case, original)


if __name__ == "__main__":
    unittest.main()
