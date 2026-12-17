from __future__ import annotations

import json
import unittest

from fastapi.testclient import TestClient

import backend.database as database
from backend.database import Base
from backend.db_models import AuditEventRecord, CounterpartyImportBatchRecord, CounterpartyRecord, RuleCenterReplayDataset, RuleCenterReplayDatasetSnapshot
from backend.main import app
from backend.security import Principal, ROLE_PERMISSIONS, get_current_principal
from tests.database_support import IsolatedTestDatabase


PRIMARY_TENANT = "tenant-demo-hengxin"
ALTERNATE_TENANT = "tenant-demo-alt"


def _principal(tenant_id: str, subject: str, role: str) -> Principal:
    return Principal(
        subject=subject,
        name=subject,
        roles=(role,),
        permissions=frozenset(ROLE_PERMISSIONS[role]),
        tenant_id=tenant_id,
        client_id=f"{tenant_id}-replay-tests",
    )


class TestRuleCenterReplayDatasets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = IsolatedTestDatabase()
        cls.db.start()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.db.stop()

    def setUp(self):
        Base.metadata.create_all(self.db.engine)
        self._clear()
        self.maker = {"Authorization": "Bearer dev-model-admin"}
        self.viewer = {"Authorization": "Bearer dev-auditor"}

    def tearDown(self):
        app.dependency_overrides.clear()
        self._clear()

    def _clear(self):
        with database.SessionLocal() as session:
            session.query(RuleCenterReplayDatasetSnapshot).delete()
            session.query(RuleCenterReplayDataset).delete()
            session.query(CounterpartyImportBatchRecord).delete()
            session.query(CounterpartyRecord).delete()
            session.query(AuditEventRecord).delete()
            session.commit()

    def _dataset(self, code="HISTORY-2026"):
        response = self.client.post(
            "/api/v1/rule-center/governance/replay-datasets",
            json={
                "code": code,
                "name": "2026 历史审批样本",
                "description": "用于候选策略发布前回放的脱敏历史样本",
            },
            headers=self.maker,
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def _as(self, principal: Principal) -> None:
        app.dependency_overrides[get_current_principal] = lambda: principal

    @staticmethod
    def _records():
        return [
            {
                "source_id": "H-001", "company_name": "甲企业", "kind": "supplier",
                "decision": "approve", "observed_on": "2026-05-01",
                "financial": {"debt_ratio": 0.3},
            },
            {
                "source_id": "H-002", "company_name": "乙企业", "kind": "customer",
                "decision": "reject", "observed_on": "2026-06-15",
                "financial": {"debt_ratio": None},
            },
        ]

    def _snapshot_payload(self, records=None):
        return {
            "source_name": "risk-warehouse",
            "schema_version": "2026.1",
            "as_of_date": "2026-06-30",
            "evidence_reference": "warehouse://risk/replay/2026H1",
            "data_classification": "deidentified",
            "field_mapping": {
                "id": "source_id",
                "name": "company_name",
                "counterparty_type": "kind",
                "financial.debt_ratio": "financial.debt_ratio",
            },
            "label_field": "decision",
            "observed_at_field": "observed_on",
            "label_evidence": {
                "provenance": "customer_system",
                "source_reference": "customer://outcomes/2026H1",
                "generated_at": "2026-06-20",
                "event_definition_reference": "label-definition://approval-outcome-v1",
            },
            "records": records or self._records(),
        }

    def _committed_counterparty_import(self):
        records = [
            {
                "counterparty_id": "H-001", "credit_code": "91440300REPLAY0001",
                "name": "甲企业", "counterparty_type": "supplier",
            },
            {
                "counterparty_id": "H-002", "credit_code": "91440300REPLAY0002",
                "name": "乙企业", "counterparty_type": "customer",
            },
        ]
        created = self.client.post(
            "/api/v1/counterparties/imports/precheck",
            headers={"Authorization": "Bearer dev-manager"},
            json={
                "import_key": "REPLAY-SOURCE-001", "file_name": "replay-source.json",
                "file_format": "json", "content": json.dumps(records, ensure_ascii=False),
                "duplicate_strategy": "reject", "field_mapping": {},
                "reason": "建立客户回放数据质量证据来源",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        batch = created.json()
        committed = self.client.post(
            f"/api/v1/counterparties/imports/{batch['id']}/commit",
            headers={"Authorization": "Bearer dev-manager"},
            json={
                "expected_row_version": batch["row_version"],
                "preview_hash": batch["preview_hash"],
                "reason": "确认质量报告并提交客户回放来源",
            },
        )
        self.assertEqual(committed.status_code, 200, committed.text)
        return committed.json()

    def test_import_builds_immutable_snapshot_and_coverage_report(self):
        dataset = self._dataset()
        imported = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=self._snapshot_payload(),
            headers=self.maker,
        )
        self.assertEqual(imported.status_code, 201, imported.text)
        snapshot = imported.json()
        self.assertEqual(snapshot["version"], 1)
        self.assertEqual(snapshot["sample_count"], 2)
        self.assertEqual(snapshot["coverage"]["label_coverage_rate"], 1)
        self.assertEqual(snapshot["coverage"]["label_distribution"], {"approve": 1, "reject": 1})
        self.assertTrue(snapshot["coverage"]["deidentification"]["passed"])
        debt = next(item for item in snapshot["coverage"]["field_coverage"] if item["path"] == "financial.debt_ratio")
        self.assertEqual(debt["coverage_rate"], 0.5)
        self.assertEqual(len(snapshot["source_hash"]), 64)
        self.assertEqual(len(snapshot["content_hash"]), 64)

        listed = self.client.get(
            "/api/v1/rule-center/governance/replay-datasets", headers=self.viewer
        )
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()[0]["latest_snapshot"]["id"], snapshot["id"])

    def test_snapshot_versions_append_and_duplicate_source_is_rejected(self):
        dataset = self._dataset()
        url = f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots"
        first_payload = self._snapshot_payload()
        first = self.client.post(url, json=first_payload, headers=self.maker)
        self.assertEqual(first.status_code, 201, first.text)
        duplicate = self.client.post(url, json=first_payload, headers=self.maker)
        self.assertEqual(duplicate.status_code, 422, duplicate.text)
        changed_records = self._records()
        changed_records[1]["decision"] = "manual_review"
        second = self.client.post(
            url, json=self._snapshot_payload(changed_records), headers=self.maker
        )
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(second.json()["version"], 2)
        versions = self.client.get(url, headers=self.viewer).json()
        self.assertEqual([item["version"] for item in versions], [2, 1])

    def test_customer_validation_snapshot_binds_verified_import_quality_evidence(self):
        batch = self._committed_counterparty_import()
        sources = self.client.get(
            "/api/v1/rule-center/governance/replay-data-sources", headers=self.maker
        )
        self.assertEqual(sources.status_code, 200, sources.text)
        self.assertEqual(sources.json()[0]["id"], batch["id"])
        self.assertTrue(sources.json()[0]["eligible"])
        self.assertEqual(sources.json()[0]["quality_report_hash"], batch["quality_report"]["report_hash"])

        dataset = self._dataset("CUSTOMER-VALIDATION")
        payload = self._snapshot_payload()
        payload.update({
            "counterparty_import_batch_id": batch["id"],
            "validation_purpose": "customer_validation",
            "business_definition_reference": "approval://data-owner/replay-v1",
        })
        response = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=payload, headers=self.maker,
        )
        self.assertEqual(response.status_code, 201, response.text)
        snapshot = response.json()
        self.assertEqual(snapshot["source_evidence"]["status"], "verified")
        self.assertEqual(
            snapshot["source_evidence"]["counterparty_import"]["quality_report_hash"],
            batch["quality_report"]["report_hash"],
        )
        self.assertEqual(snapshot["source_evidence"]["sample_linkage"]["matched_count"], 2)
        readiness = snapshot["coverage"]["readiness"]
        self.assertEqual(readiness["data_quality_evidence"], "passed")
        self.assertEqual(readiness["evidence_level"], "supervised_candidate")
        self.assertTrue(readiness["customer_validation_candidate"])

    def test_unbound_or_mismatched_customer_snapshot_is_explicitly_downgraded_or_rejected(self):
        dataset = self._dataset("CUSTOMER-GATE")
        unbound = self._snapshot_payload()
        unbound["validation_purpose"] = "customer_validation"
        response = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=unbound, headers=self.maker,
        )
        self.assertEqual(response.status_code, 201, response.text)
        readiness = response.json()["coverage"]["readiness"]
        self.assertEqual(readiness["evidence_level"], "non_supervised")
        self.assertFalse(readiness["customer_validation_candidate"])
        self.assertIn("DATA_QUALITY_EVIDENCE_MISSING", readiness["reasons"])
        self.assertIn("BUSINESS_DEFINITION_UNCONFIRMED", readiness["reasons"])

    def test_label_provenance_is_required_for_customer_validation_candidate(self):
        batch = self._committed_counterparty_import()
        dataset = self._dataset("LABEL-EVIDENCE")
        payload = self._snapshot_payload()
        payload.update({
            "counterparty_import_batch_id": batch["id"],
            "validation_purpose": "customer_validation",
            "business_definition_reference": "approval://data-owner/replay-v1",
        })
        payload.pop("label_evidence")
        response = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=payload, headers=self.maker,
        )
        self.assertEqual(response.status_code, 201, response.text)
        readiness = response.json()["coverage"]["readiness"]
        self.assertFalse(readiness["customer_validation_candidate"])
        self.assertEqual(readiness["label_provenance"], "missing")
        self.assertIn("LABEL_EVIDENCE_MISSING", readiness["reasons"])

    def test_customer_confirmed_label_requires_confirmation_and_is_hash_bound(self):
        dataset = self._dataset("LABEL-CONFIRMED")
        payload = self._snapshot_payload()
        payload["label_evidence"] = {
            "provenance": "customer_confirmed",
            "source_reference": "customer://outcomes/2026H1",
            "generated_at": "2026-06-20",
            "event_definition_reference": "label-definition://approval-outcome-v1",
        }
        missing_confirmation = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=payload, headers=self.maker,
        )
        self.assertEqual(missing_confirmation.status_code, 422, missing_confirmation.text)
        payload["label_evidence"].update({"confirmed_at": "2026-06-25", "confirmed_by": "客户数据负责人"})
        imported = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=payload, headers=self.maker,
        )
        self.assertEqual(imported.status_code, 201, imported.text)
        snapshot = imported.json()
        self.assertTrue(snapshot["coverage"]["readiness"]["customer_label_confirmed"])
        self.assertEqual(snapshot["label_evidence"]["provenance"], "customer_confirmed")
        self.assertEqual(len(snapshot["content_hash"]), 64)

        batch = self._committed_counterparty_import()
        mismatched = self._snapshot_payload([{**self._records()[0], "source_id": "NOT-IN-BATCH"}])
        mismatched["counterparty_import_batch_id"] = batch["id"]
        rejected = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=mismatched, headers=self.maker,
        )
        self.assertEqual(rejected.status_code, 422, rejected.text)
        self.assertIn("不属于绑定的客商导入批次", rejected.text)

    def test_tampered_import_quality_evidence_is_not_eligible_for_replay_binding(self):
        batch = self._committed_counterparty_import()
        with database.SessionLocal() as session:
            record = session.get(CounterpartyImportBatchRecord, batch["id"])
            quality = dict(record.quality_report_json)
            quality["status"] = "blocked"
            record.quality_report_json = quality
            session.commit()

        sources = self.client.get(
            "/api/v1/rule-center/governance/replay-data-sources", headers=self.maker
        )
        self.assertEqual(sources.status_code, 200, sources.text)
        self.assertFalse(sources.json()[0]["eligible"])
        self.assertIn("哈希校验失败", sources.json()[0]["ineligible_reason"])

        dataset = self._dataset("TAMPERED-SOURCE")
        payload = self._snapshot_payload()
        payload["counterparty_import_batch_id"] = batch["id"]
        rejected = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=payload, headers=self.maker,
        )
        self.assertEqual(rejected.status_code, 422, rejected.text)
        self.assertIn("质量报告哈希校验失败", rejected.text)

    def test_sensitive_fields_and_future_observations_are_blocked(self):
        dataset = self._dataset()
        url = f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots"
        sensitive_records = self._records()
        sensitive_records[0]["mobile"] = "13800000000"
        sensitive = self.client.post(
            url, json=self._snapshot_payload(sensitive_records), headers=self.maker
        )
        self.assertEqual(sensitive.status_code, 422, sensitive.text)
        self.assertIn("敏感字段", sensitive.text)

        future_records = self._records()
        future_records[0]["observed_on"] = "2026-07-01"
        future = self.client.post(
            url, json=self._snapshot_payload(future_records), headers=self.maker
        )
        self.assertEqual(future.status_code, 422, future.text)
        self.assertIn("晚于数据集时间截面", future.text)

    def test_duplicate_sample_ids_and_permissions_fail_closed(self):
        dataset = self._dataset()
        records = self._records()
        records[1]["source_id"] = records[0]["source_id"]
        duplicate = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{dataset['id']}/snapshots",
            json=self._snapshot_payload(records), headers=self.maker,
        )
        self.assertEqual(duplicate.status_code, 422, duplicate.text)
        self.assertIn("样本 ID 重复", duplicate.text)
        forbidden = self.client.post(
            "/api/v1/rule-center/governance/replay-datasets",
            json={"code": "NOPE", "name": "无权限", "description": "只读人员不能创建数据集"},
            headers=self.viewer,
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_datasets_snapshots_and_source_deduplication_are_tenant_scoped(self):
        primary = self._dataset("SHARED-HISTORY")
        primary_snapshot = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{primary['id']}/snapshots",
            json=self._snapshot_payload(),
            headers=self.maker,
        )
        self.assertEqual(primary_snapshot.status_code, 201, primary_snapshot.text)

        self._as(_principal(ALTERNATE_TENANT, "alt-model", "model_admin"))
        alternate = self.client.post(
            "/api/v1/rule-center/governance/replay-datasets",
            json={
                "code": "SHARED-HISTORY",
                "name": "另一租户历史样本",
                "description": "验证相同编码和源数据可按租户独立固化",
            },
        )
        self.assertEqual(alternate.status_code, 201, alternate.text)
        alternate_snapshot = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{alternate.json()['id']}/snapshots",
            json=self._snapshot_payload(),
        )
        self.assertEqual(alternate_snapshot.status_code, 201, alternate_snapshot.text)
        self.assertNotEqual(
            primary_snapshot.json()["content_hash"],
            alternate_snapshot.json()["content_hash"],
        )
        self.assertEqual(
            [item["id"] for item in self.client.get(
                "/api/v1/rule-center/governance/replay-datasets"
            ).json()],
            [alternate.json()["id"]],
        )
        hidden = self.client.get(
            f"/api/v1/rule-center/governance/replay-datasets/{primary['id']}/snapshots"
        )
        self.assertEqual(hidden.status_code, 404, hidden.text)
        blocked_import = self.client.post(
            f"/api/v1/rule-center/governance/replay-datasets/{primary['id']}/snapshots",
            json=self._snapshot_payload(),
        )
        self.assertEqual(blocked_import.status_code, 404, blocked_import.text)


if __name__ == "__main__":
    unittest.main()
