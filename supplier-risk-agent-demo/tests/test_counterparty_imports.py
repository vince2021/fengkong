from __future__ import annotations

import json
import unittest
from copy import deepcopy

from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

import backend.database as database
from backend.counterparty_repository import CounterpartyRepository
from backend.db_models import AuditEventRecord, CounterpartyImportBatchRecord, CounterpartyRecord
from backend.main import app
from backend.repository import clear_persistent_data
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from tests.database_support import IsolatedTestDatabase


class CounterpartyImportApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.test_database = IsolatedTestDatabase()
        cls.test_database.start()
        with database.SessionLocal() as session:
            seed_from_pool_json(session)
            seed_all(session=session)
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.test_database.stop()

    def setUp(self) -> None:
        with database.SessionLocal() as session:
            clear_persistent_data(session)
            for row in session.scalars(
                select(CounterpartyRecord).where(CounterpartyRecord.counterparty_id.like("cp_import_%"))
            ).all():
                session.delete(row)
            session.commit()
        self.manager = {"Authorization": "Bearer dev-manager"}
        self.risk = {"Authorization": "Bearer dev-risk"}
        self.admin = {"Authorization": "Bearer dev-admin"}
        self.client_headers = {"Authorization": "Bearer dev-client"}

    @staticmethod
    def row(counterparty_id: str = "cp_import_001", credit_code: str = "91440300IMPORT001") -> dict:
        return {
            "id": counterparty_id,
            "credit_code": credit_code,
            "name": f"批量导入企业{counterparty_id[-3:]}",
            "counterparty_type": "supplier",
            "industry": "manufacturing",
            "cooperation_status": "active",
            "is_key_counterparty": False,
            "requested_limit": 1200000,
            "current_limit": 300000,
            "current_payment_term_days": 30,
            "external": {"registration_status": "存续"},
            "internal": {"orders_12m": 12},
            "financial": {"overdue_rate": 0.01},
            "custom_source_tag": "migration-wave-1",
        }

    def payload(self, import_key: str, rows: list[dict], **overrides) -> dict:
        payload = {
            "import_key": import_key,
            "file_name": f"{import_key}.json",
            "file_format": "json",
            "content": json.dumps(rows, ensure_ascii=False),
            "duplicate_strategy": "reject",
            "field_mapping": {},
            "reason": "客户首批客商主数据迁移预检",
        }
        payload.update(overrides)
        return payload

    def precheck(self, import_key: str, rows: list[dict], **overrides) -> dict:
        response = self.client.post(
            "/api/v1/counterparties/imports/precheck",
            headers=self.manager,
            json=self.payload(import_key, rows, **overrides),
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def commit(self, batch: dict, **overrides):
        payload = {
            "expected_row_version": batch["row_version"],
            "preview_hash": batch["preview_hash"],
            "reason": "确认预检结果并提交客户迁移批次",
        }
        payload.update(overrides)
        return self.client.post(
            f"/api/v1/counterparties/imports/{batch['id']}/commit",
            headers=self.manager,
            json=payload,
        )

    def test_import_json_type_changes_round_trip_with_hash_version_and_audit(self) -> None:
        current = None
        for index, value in enumerate((0, False, 0, 1, True, 1)):
            with self.subTest(value=value, kind=type(value).__name__):
                row = self.row()
                # Unknown customer fields retain their JSON types; known numeric
                # import columns still follow their existing conversion contract.
                for section in ("external", "internal", "financial"):
                    row[section]["type_probe"] = {"nested": value}
                row["extensions"] = {"type_probe": {"nested": value}}
                batch = self.precheck(f"JSON-TYPE-{index}", [row], duplicate_strategy="update")
                committed = self.commit(batch)
                self.assertEqual(committed.status_code, 200, committed.text)
                response = self.client.get(f"/api/v1/counterparties/{row['id']}", headers=self.manager)
                self.assertEqual(response.status_code, 200, response.text)
                loaded = response.json()
                if current is not None:
                    self.assertEqual(loaded["row_version"], current["row_version"] + 1)
                    self.assertNotEqual(loaded["profile_hash"], current["profile_hash"])
                for actual in (loaded["external"]["type_probe"]["nested"], loaded["internal"]["type_probe"]["nested"],
                        loaded["financial"]["type_probe"]["nested"], loaded["type_probe"]["nested"]):
                    self.assertIs(type(actual), type(value))
                    self.assertEqual(actual, value)
                with database.SessionLocal() as session:
                    record = CounterpartyRepository(session)._record("tenant-demo-hengxin", row["id"])
                    self.assertEqual(record.profile_hash, CounterpartyRepository._profile_hash(record))
                    self.assertIs(type(record.extensions_json["type_probe"]["nested"]), type(value))
                history = self.client.get(f"/api/v1/counterparties/{row['id']}/history", headers=self.manager)
                self.assertEqual(history.status_code, 200, history.text)
                latest = history.json()[0]
                self.assertEqual(latest["row_version"], loaded["row_version"])
                self.assertTrue({"external", "internal", "financial", "type_probe"}.issubset(latest["changed_fields"]))
                current = loaded

    def supplement_fixture(self, identifier="cp_import_supp_001", credit_code="SUPPLEMENTTEST001", tech_overrides=None) -> tuple[dict, dict]:
        row = self.row(identifier, credit_code)
        row["extensions"] = {"tech_enterprise": {"rd_staff_ratio": 0.07, "software_copyright_count": 5,
            "audited_financial_report": True, "bank_credit_count": 12, "opaque_customer_field": {"keep": [0, False, None]}},
            "other_customer_data": {"preserve": "原资料"}}
        row["extensions"]["tech_enterprise"].update(tech_overrides or {})
        batch = self.precheck(f"SUPP-BASE-{identifier}", [row])
        self.assertEqual(self.commit(batch).status_code, 200)
        request = {"request_id": f"SUPP-CHECK-{identifier}", "counterparty_id": identifier,
            "assets": {"model_key": "tech_enterprise_basic"}, "metadata": {"scenario": "enterprise_rating"}}
        checked = self.client.post("/api/v1/decisions/input-readiness", headers=self.manager, json=request)
        self.assertEqual(checked.status_code, 200, checked.text)
        payload = {"assets": request["assets"], "readiness_hash": checked.json()["readiness"]["readiness_hash"],
            "values": {"extensions.tech_enterprise.rd_staff_ratio": 0.08,
                "extensions.tech_enterprise.software_copyright_count": 0,
                "extensions.tech_enterprise.audited_financial_report": False}}
        return request, payload

    def test_supplement_compares_diagnostics_on_one_fixed_graph_without_claiming_quality(self) -> None:
        request, payload = self.supplement_fixture(tech_overrides={"rd_staff_ratio": None,
            "software_copyright_count": None, "audited_financial_report": None})
        response = self.supplement_preview(request["counterparty_id"], payload)
        self.assertEqual(response.status_code, 200, response.text)
        comparison = response.json()["input_comparison"]
        self.assertEqual(comparison["scope"], "scoring_inputs_only")
        self.assertTrue(comparison["read_only"])
        self.assertFalse(comparison["before"]["ready_for_scoring"])
        self.assertTrue(comparison["after"]["ready_for_scoring"])
        self.assertEqual(comparison["available_delta"], 3)
        self.assertEqual(comparison["after"]["blocking_count"], 0)
        self.assertEqual(set(comparison["resolved_blocking_fields"]), {
            "tech_enterprise.rd_staff_ratio", "tech_enterprise.software_copyright_count", "tech_enterprise.audited_financial_report"})
        self.assertEqual(len(comparison["field_changes"]), 3)
        self.assertNotIn("ready_for_execution_inputs", comparison)
        self.assertNotIn("quality_gate", comparison)
        from backend.repository import content_hash
        self.assertEqual(content_hash({key: value for key, value in comparison.items() if key != "comparison_hash"}), comparison["comparison_hash"])
        current = self.client.get(f"/api/v1/counterparties/{request['counterparty_id']}", headers=self.manager).json()
        self.assertIsNone(current["tech_enterprise"]["rd_staff_ratio"])
        self.assertEqual(current["row_version"], 1)

    def supplement_preview(self, identifier, payload):
        return self.client.post(f"/api/v1/counterparties/{identifier}/supplement-draft", headers=self.manager, json=payload)

    def test_screening_contract_governance_to_supplement_import_and_frozen_decision(self):
        from backend.dependencies import demo_repository
        from backend.db_models import DecisionExecutionRecord
        from backend.tenant_asset_repository import TenantAssetRepository
        from tests.test_screening_input_contract import input_binding

        code = "eri_shareholder_changes_1y"
        path = "external.shareholder_change_count_1y"
        identifier = "cp_import_screening_001"
        row = demo_repository.get_counterparty("cp_supplier_low_001")
        row.update(id=identifier, credit_code="SCREENCONTRACT001")
        row["external"].pop("shareholder_change_count_1y", None)
        self.assertEqual(self.commit(self.precheck("SCREEN-BASE-001", [row])).status_code, 200)
        request = {"request_id": "SCREEN-CHECK-001", "counterparty_id": identifier,
            "assets": {"model_key": "general"}, "metadata": {"scenario": "enterprise_rating"}}
        before = self.client.post("/api/v1/decisions/input-readiness", headers=self.manager, json=request)
        self.assertEqual(before.status_code, 200, before.text)
        model_admin = {"Authorization": "Bearer dev-model-admin"}
        binding = self.client.post("/api/v1/tenant-assets/bindings", headers=model_admin, json={
            "asset_type": "indicator", "asset_code": code, "binding_mode": "inherit_active",
            "allow_tenant_override": True, "reason": "配置筛查输入合同与供数责任"})
        self.assertEqual(binding.status_code, 201, binding.text)
        with database.SessionLocal() as session:
            config = TenantAssetRepository(session).resolve("tenant-demo-hengxin", "indicator", code)["config"]
        contract = input_binding(path, unit="次")
        config["scoring_json"]["input_contracts"] = [contract]
        created = self.client.post("/api/v1/tenant-assets/overrides", headers=model_admin, json={
            "asset_type": "indicator", "asset_code": code, "config": config, "reason": "声明近一年股东变更供数口径"})
        self.assertEqual(created.status_code, 201, created.text)
        submitted = self.client.post(f"/api/v1/tenant-assets/overrides/{created.json()['id']}/submit", headers=model_admin,
            json={"expected_row_version": created.json()["row_version"], "reason": "提交筛查供数口径独立复核"})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        review = {"expected_row_version": submitted.json()["row_version"], "decision": "approve", "comment": "已核对次数单位及工商观察窗口"}
        own = self.client.post(f"/api/v1/tenant-assets/overrides/{created.json()['id']}/review", headers=model_admin, json=review)
        self.assertNotEqual(own.status_code, 200)
        approved = self.client.post(f"/api/v1/tenant-assets/overrides/{created.json()['id']}/review", headers=self.risk, json=review)
        self.assertEqual(approved.status_code, 200, approved.text)
        checked = self.client.post("/api/v1/decisions/input-readiness", headers=self.manager, json=request)
        self.assertEqual(checked.status_code, 200, checked.text)
        report = checked.json()
        supply = next(item for item in report["supply_contract"]["fields"] if item["field_path"] == path)
        self.assertEqual(supply["scopes"], ["screening"])
        self.assertIsNone(supply["exclusion_reason"])
        payload = {"assets": request["assets"], "readiness_hash": report["readiness"]["readiness_hash"], "values": {path: 0}}
        stale = self.supplement_preview(identifier, {**payload, "readiness_hash": before.json()["readiness"]["readiness_hash"]})
        self.assertEqual(stale.status_code, 409, stale.text)
        for value in ("0", False):
            invalid = self.supplement_preview(identifier, {**payload, "values": {path: value}})
            self.assertEqual(invalid.status_code, 422, invalid.text)
        preview = self.supplement_preview(identifier, payload)
        self.assertEqual(preview.status_code, 200, preview.text)
        draft = preview.json()
        self.assertEqual(draft["input_comparison"]["available_delta"], 0)
        self.assertEqual(draft["screening_comparison"]["evaluated_delta"], 1)
        self.assertEqual(draft["supply_contract_hash"], report["supply_contract"]["contract_hash"])
        self.assertEqual(self.client.get(f"/api/v1/counterparties/{identifier}", headers=self.manager).json()["row_version"], 1)
        prepared = self.supplement_precheck(draft, "SCREEN-SUPPLEMENT-001")
        self.assertEqual(prepared.status_code, 201, prepared.text)
        self.assertEqual(self.commit(prepared.json()).status_code, 200)
        decision = self.client.post("/api/v1/decisions", headers={"Authorization": "Bearer dev-integration"},
            json={**request, "request_id": "SCREEN-DECISION-001"})
        self.assertEqual(decision.status_code, 200, decision.text)
        evidence = decision.json()["trace"]["input"]["screening_readiness"]
        field = next(item for item in evidence["input_fields"] if item["indicator_code"] == code)
        self.assertEqual(field["field_contract"]["unit"], "次")
        self.assertEqual(field["indicator_version"], "tenant-v1")
        evaluated = next(item for item in evidence["indicators"] if item["indicator_code"] == code)
        self.assertEqual(evaluated["evaluation_status"], "evaluated")
        with database.SessionLocal() as session:
            execution = session.scalars(select(DecisionExecutionRecord).where(DecisionExecutionRecord.request_id == "SCREEN-DECISION-001")).one()
            frozen = next(item for item in execution.asset_snapshot_json["indicators"] if item["code"] == code)
            self.assertEqual(frozen["definition"]["scoring_json"]["input_contracts"], [contract])

        # A later individually valid contract must not override a conflicting model unit.
        config["field_path"] = "external.established_years"
        config["scoring_json"]["input_contracts"] = [input_binding("external.established_years", unit="万元")]
        conflict = self.client.post("/api/v1/tenant-assets/overrides", headers=model_admin, json={
            "asset_type": "indicator", "asset_code": code, "config": config, "reason": "验证跨评分筛查字段口径冲突"})
        self.assertEqual(conflict.status_code, 201, conflict.text)
        submitted = self.client.post(f"/api/v1/tenant-assets/overrides/{conflict.json()['id']}/submit", headers=model_admin,
            json={"expected_row_version": conflict.json()["row_version"], "reason": "提交跨作用域口径验证版本"})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        approved = self.client.post(f"/api/v1/tenant-assets/overrides/{conflict.json()['id']}/review", headers=self.risk,
            json={**review, "expected_row_version": submitted.json()["row_version"]})
        self.assertEqual(approved.status_code, 200, approved.text)
        current = self.client.post("/api/v1/decisions/input-readiness", headers=self.manager, json=request)
        self.assertEqual(current.status_code, 200, current.text)
        fields = current.json()["supply_contract"]["fields"]
        conflicted = next(item for item in fields if item["field_path"] == "external.established_years")
        self.assertIn("冲突", conflicted["exclusion_reason"])
        denied = self.supplement_preview(identifier, {"assets": request["assets"],
            "readiness_hash": current.json()["readiness"]["readiness_hash"], "values": {"external.established_years": 1}})
        self.assertEqual(denied.status_code, 422, denied.text)
        with database.SessionLocal() as session:
            execution = session.scalars(select(DecisionExecutionRecord).where(DecisionExecutionRecord.request_id == "SCREEN-DECISION-001")).one()
            old = next(item for item in execution.asset_snapshot_json["indicators"] if item["code"] == code)
            self.assertEqual(old, frozen)

    def supplement_precheck(self, draft, key):
        return self.client.post("/api/v1/counterparties/imports/precheck", headers=self.manager,
            json=self.payload(key, [], content=draft["content"], duplicate_strategy="update"))

    def test_supplement_preview_preserves_full_storage_without_writes_then_uses_atomic_import(self) -> None:
        request, payload = self.supplement_fixture()
        writes = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")):
                writes.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            response = self.supplement_preview(request["counterparty_id"], payload)
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(writes, [])
        self.assertEqual(response.headers["cache-control"], "no-store")
        draft = response.json()
        self.assertTrue(draft["read_only"])
        self.assertEqual(len(draft["changes"]), 3)
        document = json.loads(draft["content"])
        merged = document["records"][0]
        self.assertEqual((merged["current_limit"], merged["current_payment_term_days"]), (300000, 30))
        self.assertEqual(merged["internal"], {"orders_12m": 12})
        self.assertEqual(merged["extensions"]["custom_source_tag"], "migration-wave-1")
        tech = merged["extensions"]["tech_enterprise"]
        self.assertEqual(tech["opaque_customer_field"], {"keep": [0, False, None]})
        self.assertEqual((tech["bank_credit_count"], tech["software_copyright_count"], tech["audited_financial_report"], tech["rd_staff_ratio"]), (12, 0, False, 0.08))
        self.assertNotIn("profile_hash", merged)
        checked = self.supplement_precheck(draft, "SUPP-APPLY-001")
        self.assertEqual(checked.status_code, 201, checked.text)
        self.assertEqual(checked.json()["status"], "prechecked")
        lineage = checked.json()["quality_report"]["supplement_lineage"]
        self.assertFalse(lineage["inherited_fields_are_new_source_evidence"])
        self.assertEqual(len(lineage["subjects"][0]["changed_paths"]), 3)
        self.assertEqual(self.commit(checked.json()).status_code, 200)
        final = self.client.get(f"/api/v1/counterparties/{request['counterparty_id']}", headers=self.manager).json()
        self.assertEqual(final["tech_enterprise"], tech)
        self.assertEqual(final["other_customer_data"], {"preserve": "原资料"})
        request["request_id"] = "SUPP-VERIFY-SOURCE-001"
        request["input_evidence"] = {"counterparty_import_batch_id": checked.json()["id"], "require_quality_evidence": True}
        verified = self.client.post("/api/v1/decisions/input-readiness", headers=self.manager, json=request)
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertTrue(verified.json()["quality_gate"]["ready"])

    def test_supplement_detects_changes_before_preview_before_precheck_and_before_commit(self) -> None:
        request, payload = self.supplement_fixture()
        identifier = request["counterparty_id"]
        draft = self.supplement_preview(identifier, payload).json()
        update = self.client.patch(f"/api/v1/counterparties/{identifier}", headers=self.manager,
            json={"expected_row_version": 1, "name": "并发修改后的企业名称", "reason": "验证补数读取之后的并发修改"})
        self.assertEqual(update.status_code, 200, update.text)
        stale_preview = self.supplement_preview(identifier, payload)
        self.assertEqual(stale_preview.status_code, 409, stale_preview.text)
        self.assertEqual(stale_preview.json()["detail"]["code"], "COUNTERPARTY_SUPPLEMENT_BASELINE_STALE")
        stale_precheck = self.supplement_precheck(draft, "SUPP-STALE-PRECHECK")
        self.assertEqual(stale_precheck.status_code, 201, stale_precheck.text)
        self.assertEqual(stale_precheck.json()["status"], "blocked")
        self.assertEqual(stale_precheck.json()["row_receipts"][0]["errors"][0]["code"], "COUNTERPARTY_SUPPLEMENT_BASELINE_STALE")
        request["request_id"] = "SUPP-FRESH-CHECK-001"
        fresh = self.client.post("/api/v1/decisions/input-readiness", headers=self.manager, json=request)
        payload["readiness_hash"] = fresh.json()["readiness"]["readiness_hash"]
        fresh_draft = self.supplement_preview(identifier, payload)
        self.assertEqual(fresh_draft.status_code, 200, fresh_draft.text)
        ready = self.supplement_precheck(fresh_draft.json(), "SUPP-STALE-COMMIT")
        self.assertEqual(ready.json()["status"], "prechecked")
        changed = self.client.patch(f"/api/v1/counterparties/{identifier}", headers=self.manager,
            json={"expected_row_version": update.json()["row_version"], "name": "预检后再次并发更新企业", "reason": "验证补数预检之后的并发修改"})
        self.assertEqual(changed.status_code, 200, changed.text)
        committed = self.commit(ready.json())
        self.assertEqual(committed.status_code, 409, committed.text)
        self.assertEqual(committed.json()["detail"]["code"], "COUNTERPARTY_IMPORT_STALE")

    def test_supplement_types_identity_and_model_paths_cannot_silently_change(self) -> None:
        request, payload = self.supplement_fixture()
        for values in ({"extensions.tech_enterprise.rd_staff_ratio": "0.08"},
            {"extensions.tech_enterprise.audited_financial_report": "false"}, {"name": "另一户企业"},
            {"current_limit": 1}, {"extensions.not_in_this_model": 1}, {"extensions.tech_enterprise.rd_staff_ratio": None},
            {"extensions.tech_enterprise.rd_staff_ratio": True}, {"requested_limit": -1}):
            with self.subTest(values=values):
                response = self.supplement_preview(request["counterparty_id"], {**payload, "values": values})
                self.assertEqual(response.status_code, 422, response.text)
        detail = self.client.get(f"/api/v1/counterparties/{request['counterparty_id']}", headers=self.manager).json()
        self.assertEqual(detail["row_version"], 1)
        self.assertEqual(detail["tech_enterprise"]["rd_staff_ratio"], 0.07)

    def test_supplement_document_baselines_configuration_and_full_record_integrity(self) -> None:
        request, payload = self.supplement_fixture()
        draft = self.supplement_preview(request["counterparty_id"], payload).json()
        original = json.loads(draft["content"])
        for index, alteration in enumerate(("record", "drop", "baseline", "tenant", "schema", "identifier")):
            with self.subTest(alteration=alteration):
                document = deepcopy(original)
                if alteration == "record": document["records"][0]["current_limit"] = 0
                if alteration == "drop": document["records"][0].pop("internal")
                if alteration == "baseline": document.pop("baselines")
                if alteration == "tenant": document["tenant_id"] = "other-tenant"
                if alteration == "schema": document["schema_version"] = "counterparty-supplement-import-v99"
                if alteration == "identifier": document["records"][0]["counterparty_id"] = {}
                result = self.supplement_precheck({**draft, "content": json.dumps(document)}, f"SUPP-TAMPER-{index}")
                if alteration in {"record", "drop"}:
                    self.assertEqual(result.status_code, 201, result.text)
                    self.assertEqual(result.json()["status"], "blocked")
                    self.assertEqual(result.json()["row_receipts"][0]["errors"][0]["code"], "COUNTERPARTY_SUPPLEMENT_DOCUMENT_CHANGED")
                else:
                    self.assertEqual(result.status_code, 422, result.text)
        for index, config in enumerate(({"duplicate_strategy": "reject"}, {"field_mapping": {"name": "name"}})):
            invalid_payload = self.payload(f"SUPP-BAD-CONFIG-{index}", [], content=draft["content"], duplicate_strategy="update")
            invalid_payload.update(config)
            result = self.client.post("/api/v1/counterparties/imports/precheck", headers=self.manager,
                json=invalid_payload)
            self.assertEqual(result.status_code, 422, result.text)
            self.assertEqual(result.json()["detail"]["code"], "COUNTERPARTY_SUPPLEMENT_CONFIG_INVALID")

    def test_supplement_preview_enforces_tenant_and_permissions(self) -> None:
        request, payload = self.supplement_fixture()
        path = f"/api/v1/counterparties/{request['counterparty_id']}/supplement-draft"
        for token in ("dev-auditor", "dev-integration", "dev-client"):
            with self.subTest(token=token):
                self.assertEqual(self.client.post(path, headers={"Authorization": f"Bearer {token}"}, json=payload).status_code, 403)
        self.assertEqual(self.client.post(path, json=payload).status_code, 401)
        self.assertEqual(self.client.post(path, headers=self.admin, json=payload).status_code, 404)

    def test_supplement_multi_subject_conflict_rolls_back_earlier_rows_and_archive_blocks(self) -> None:
        first, values = self.supplement_fixture()
        second, second_values = self.supplement_fixture("cp_import_supp_002", "SUPPLEMENTTEST002")
        one = json.loads(self.supplement_preview(first["counterparty_id"], values).json()["content"])
        two = json.loads(self.supplement_preview(second["counterparty_id"], second_values).json()["content"])
        combined = {**one, "records": one["records"] + two["records"],
            "baselines": {**one["baselines"], **two["baselines"]}, "patches": {**one["patches"], **two["patches"]}}
        draft = {"content": json.dumps(combined)}
        checked = self.supplement_precheck(draft, "SUPP-MULTI-ATOMIC")
        self.assertEqual(checked.status_code, 201, checked.text)
        self.assertEqual(checked.json()["status"], "prechecked")
        archived = self.client.post(f"/api/v1/counterparties/{second['counterparty_id']}/archive", headers=self.manager,
            json={"expected_row_version": 1, "reason": "验证受控补数多户原子性与归档阻断"})
        self.assertEqual(archived.status_code, 200, archived.text)
        committed = self.commit(checked.json())
        self.assertEqual(committed.status_code, 409, committed.text)
        unchanged = self.client.get(f"/api/v1/counterparties/{first['counterparty_id']}", headers=self.manager).json()
        self.assertEqual(unchanged["row_version"], 1)
        self.assertEqual(unchanged["tech_enterprise"]["rd_staff_ratio"], 0.07)
        blocked = self.supplement_precheck(draft, "SUPP-MULTI-ARCHIVED")
        self.assertEqual(blocked.status_code, 201, blocked.text)
        self.assertEqual(blocked.json()["status"], "blocked")
        self.assertIn("COUNTERPARTY_SUPPLEMENT_BASELINE_STALE", [error["code"] for error in blocked.json()["row_receipts"][1]["errors"]])
        self.assertEqual(self.supplement_preview(second["counterparty_id"], second_values).status_code, 404)

    def test_supplement_recursive_merge_preserves_nulls_objects_and_rejects_destructive_shapes(self) -> None:
        from backend.counterparty_supplement import merge_supplement
        from backend.counterparty_repository import CounterpartyError
        base = {**self.row(), "counterparty_id": "cp_import_merge", "extensions": {"details": {"keep": None, "flag": True, "count": 5}, "scalar": 2}}
        base.pop("id")
        base.pop("custom_source_tag")
        original = deepcopy(base)
        merged, changes = merge_supplement(base, {"extensions.details": {"keep": None, "flag": False, "count": 0}, "extensions.not_provided": {"empty": None}})
        self.assertEqual(base, original)
        self.assertEqual(merged["extensions"]["details"], {"keep": None, "flag": False, "count": 0})
        self.assertNotIn("not_provided", merged["extensions"])
        self.assertEqual(len(changes), 2)
        for values in ({"extensions.details": "replace"}, {"extensions.scalar.child": 1},
            {"extensions.details": {"a": 1}, "extensions.details.count": 2},
            {"extensions.__proto__.x": 1}, {"extensions.details": {"constructor": 1}}):
            with self.subTest(values=values):
                with self.assertRaises(CounterpartyError):
                    merge_supplement(base, values)

    def test_committed_import_decision_draft_is_read_only_and_pages_at_100(self) -> None:
        rows = [self.row(f"cp_import_draft_{index:03d}",f"STAGE175DRAFT{index:05d}") for index in range(105)]
        batch = self.precheck("CP-IMPORT-DRAFT-PAGING", rows)
        self.assertEqual(self.commit(batch).status_code, 200)
        writes = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")):
                writes.append(statement)
        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            first = self.client.get(f"/api/v1/counterparties/imports/{batch['id']}/decision-draft",headers=self.manager)
            second = self.client.get(f"/api/v1/counterparties/imports/{batch['id']}/decision-draft?offset=100",headers=self.manager)
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(writes, [])
        self.assertEqual(first.headers["cache-control"], "no-store")
        self.assertEqual((first.json()["total"],len(first.json()["items"]),len(second.json()["items"])),(105,100,5))
        self.assertEqual([item["id"] for item in first.json()["items"]+second.json()["items"]],[row["id"] for row in rows])
        self.assertEqual(first.json()["source_batch_id"],batch["id"])
        self.assertTrue(first.json()["require_quality_evidence"])
        self.assertEqual(first.json()["scope"],"selection_draft_only")
        self.assertEqual(first.json()["excluded"],[])
        self.assertEqual(self.client.get(f"/api/v1/counterparties/imports/{batch['id']}/decision-draft?limit=101",headers=self.manager).status_code,422)

    def test_import_decision_draft_excludes_skipped_archived_changed_and_missing_subjects(self) -> None:
        original = self.precheck("CP-IMPORT-DRAFT-BASE",[self.row()])
        self.assertEqual(self.commit(original).status_code,200)
        rows = [self.row()] + [self.row(f"cp_import_{index:03d}",f"STAGE175MIXED{index:05d}") for index in range(2,6)]
        batch = self.precheck("CP-IMPORT-DRAFT-MIXED",rows,duplicate_strategy="skip")
        self.assertEqual(self.commit(batch).status_code,200)
        archived = self.client.post("/api/v1/counterparties/cp_import_002/archive",headers=self.manager,json={"expected_row_version":1,"reason":"验证归档主体不进入决策草稿"})
        self.assertEqual(archived.status_code,200,archived.text)
        changed = self.client.patch("/api/v1/counterparties/cp_import_003",headers=self.manager,json={"name":"导入后已调整名称企业","expected_row_version":1,"reason":"验证导入后的画像变化"})
        self.assertEqual(changed.status_code,200,changed.text)
        with database.SessionLocal() as session:
            missing = session.scalars(select(CounterpartyRecord).where(CounterpartyRecord.tenant_id=="tenant-demo-hengxin",CounterpartyRecord.counterparty_id=="cp_import_004")).one()
            session.delete(missing)
            session.commit()
        response = self.client.get(f"/api/v1/counterparties/imports/{batch['id']}/decision-draft",headers=self.manager)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual([item["id"] for item in response.json()["items"]],["cp_import_005"])
        self.assertEqual({row["counterparty_id"]:row["reason"] for row in response.json()["excluded"]},{
            "cp_import_001":"not_written_by_batch","cp_import_002":"counterparty_archived","cp_import_003":"profile_changed","cp_import_004":"counterparty_missing",
        })

    def test_import_decision_draft_requires_committed_evidence_and_permissions(self) -> None:
        batch = self.precheck("CP-IMPORT-DRAFT-AUTH",[self.row()])
        path = f"/api/v1/counterparties/imports/{batch['id']}/decision-draft"
        self.assertEqual(self.client.get(path,headers=self.manager).status_code,422)
        self.assertEqual(self.commit(batch).status_code,200)
        for token in ("dev-auditor","dev-integration","dev-client"):
            with self.subTest(token=token):
                self.assertEqual(self.client.get(path,headers={"Authorization":f"Bearer {token}"}).status_code,403)
        self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.get(path,headers=self.admin).status_code,404)
        self.assertEqual(self.client.get(path,headers=self.manager).status_code,200)

    def test_import_decision_draft_accepts_updates_and_rejects_tampered_sources(self) -> None:
        row = self.row()
        original = self.precheck("CP-IMPORT-DRAFT-UPDATE-BASE",[row])
        self.assertEqual(self.commit(original).status_code,200)
        row["name"] = "已由本批次更新的合成企业"
        batch = self.precheck("CP-IMPORT-DRAFT-UPDATE",[row],duplicate_strategy="update")
        self.assertEqual(self.commit(batch).status_code,200)
        path = f"/api/v1/counterparties/imports/{batch['id']}/decision-draft"
        response = self.client.get(path,headers=self.manager)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["items"][0]["name"],row["name"])
        for attribute in ("source_content","preview_hash","quality_report_json"):
            with self.subTest(attribute=attribute):
                with database.SessionLocal() as session:
                    record = session.get(CounterpartyImportBatchRecord,batch["id"])
                    previous = deepcopy(getattr(record,attribute))
                    setattr(record,attribute,{} if attribute=="quality_report_json" else "tampered")
                    session.commit()
                rejected = self.client.get(path,headers=self.manager)
                self.assertEqual(rejected.status_code,422,rejected.text)
                self.assertEqual(rejected.json()["detail"]["code"],"COUNTERPARTY_IMPORT_DRAFT_SOURCE_INVALID")
                with database.SessionLocal() as session:
                    record = session.get(CounterpartyImportBatchRecord,batch["id"])
                    setattr(record,attribute,previous)
                    session.commit()

    def test_json_precheck_is_idempotent_and_commit_is_atomic_and_audited(self) -> None:
        rows = [self.row(), self.row("cp_import_002", "91440300IMPORT002")]
        payload = self.payload("CP-IMPORT-JSON-001", rows)
        first = self.client.post("/api/v1/counterparties/imports/precheck", headers=self.manager, json=payload)
        replay = self.client.post("/api/v1/counterparties/imports/precheck", headers=self.manager, json=payload)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(replay.status_code, 201, replay.text)
        batch = first.json()
        self.assertFalse(batch["idempotent"])
        self.assertTrue(replay.json()["idempotent"])
        self.assertEqual((batch["status"], batch["total_count"], batch["create_count"]), ("prechecked", 2, 2))
        self.assertEqual(len(batch["source_hash"]), 64)
        self.assertEqual(batch["row_receipts"][0]["action"], "create")
        quality = batch["quality_report"]
        self.assertEqual((quality["contract_version"], quality["status"]), ("counterparty-master-v1", "passed"))
        self.assertEqual(quality["required_mapping_coverage_rate"], 1)
        self.assertEqual(quality["required_value_coverage_rate"], 1)
        self.assertIn("custom_source_tag", quality["unmapped_source_fields"])
        self.assertEqual(len(quality["report_hash"]), 64)

        changed = deepcopy(payload)
        changed["content"] = json.dumps([self.row("cp_import_003", "91440300IMPORT003")], ensure_ascii=False)
        conflict = self.client.post("/api/v1/counterparties/imports/precheck", headers=self.manager, json=changed)
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(conflict.json()["detail"]["code"], "COUNTERPARTY_IMPORT_KEY_CONFLICT")

        committed = self.commit(batch)
        self.assertEqual(committed.status_code, 200, committed.text)
        self.assertEqual((committed.json()["status"], committed.json()["committed_count"]), ("committed", 2))
        repeated = self.commit(batch)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertTrue(repeated.json()["idempotent"])

        detail = self.client.get("/api/v1/counterparties/cp_import_001", headers=self.risk)
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["source_type"], "batch_import")
        self.assertEqual(detail.json()["custom_source_tag"], "migration-wave-1")
        with database.SessionLocal() as session:
            events = session.scalars(
                select(AuditEventRecord).where(
                    AuditEventRecord.aggregate_id == "tenant-demo-hengxin:CP-IMPORT-JSON-001"
                ).order_by(AuditEventRecord.created_at)
            ).all()
            self.assertEqual([event.event_type for event in events], [
                "counterparty_import_prechecked", "counterparty_import_committed",
            ])
            cp_event = session.scalars(select(AuditEventRecord).where(
                AuditEventRecord.aggregate_id == "tenant-demo-hengxin:cp_import_001"
            )).one()
            self.assertEqual(cp_event.payload["import_key"], "CP-IMPORT-JSON-001")
            self.assertEqual(cp_event.payload["preview_hash"], batch["preview_hash"])

    def test_blocked_precheck_returns_every_row_error_and_cannot_commit(self) -> None:
        duplicate = self.row()
        invalid = self.row("cp_import_003", "91440300IMPORT003")
        invalid["counterparty_type"] = "partner"
        batch = self.precheck("CP-IMPORT-BLOCKED-001", [duplicate, duplicate, invalid])
        self.assertEqual(batch["status"], "blocked")
        self.assertEqual(batch["invalid_count"], 3)
        self.assertEqual(batch["row_receipts"][0]["errors"][0]["code"], "DUPLICATE_IN_FILE")
        self.assertTrue(any(error["field"] == "counterparty_type" for error in batch["row_receipts"][2]["errors"]))
        self.assertEqual(batch["quality_report"]["status"], "blocked")
        issue_codes = {item["code"] for item in batch["quality_report"]["issues"]}
        self.assertIn("DUPLICATE_IN_FILE", issue_codes)
        self.assertFalse(batch["quality_report"]["gate"]["passed"])

        response = self.commit(batch)
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["detail"]["code"], "COUNTERPARTY_IMPORT_BLOCKED")
        self.assertEqual(self.client.get("/api/v1/counterparties/cp_import_001", headers=self.risk).status_code, 404)

    def test_blocked_batch_can_export_receipt_and_copy_a_tenant_scoped_correction_draft(self) -> None:
        duplicate = self.row()
        batch = self.precheck("CP-IMPORT-CORRECT-001", [duplicate, duplicate])

        receipt = self.client.get(
            f"/api/v1/counterparties/imports/{batch['id']}/receipt.csv", headers=self.risk
        )
        self.assertEqual(receipt.status_code, 200, receipt.text)
        self.assertTrue(receipt.content.startswith(b"\xef\xbb\xbf"))
        decoded = receipt.content.decode("utf-8-sig")
        self.assertIn("行号,客商编号,统一社会信用代码,处理动作", decoded)
        self.assertIn("DUPLICATE_IN_FILE", decoded)
        self.assertIn("attachment", receipt.headers["content-disposition"])

        draft = self.client.get(
            f"/api/v1/counterparties/imports/{batch['id']}/correction-draft", headers=self.manager
        )
        self.assertEqual(draft.status_code, 200, draft.text)
        self.assertEqual(draft.json()["source_batch_id"], batch["id"])
        self.assertEqual(draft.json()["content"], json.dumps([duplicate, duplicate], ensure_ascii=False))
        self.assertNotEqual(draft.json()["suggested_import_key"], batch["import_key"])
        self.assertEqual(
            self.client.get(
                f"/api/v1/counterparties/imports/{batch['id']}/correction-draft", headers=self.risk
            ).status_code,
            403,
        )

        ready = self.precheck("CP-IMPORT-CORRECT-READY", [self.row("cp_import_ready", "91440300IMPORTRDY1")])
        denied = self.client.get(
            f"/api/v1/counterparties/imports/{ready['id']}/correction-draft", headers=self.manager
        )
        self.assertEqual(denied.status_code, 422, denied.text)
        self.assertEqual(denied.json()["detail"]["code"], "COUNTERPARTY_IMPORT_NOT_BLOCKED")

    def test_csv_field_mapping_coerces_types_and_preserves_nested_values(self) -> None:
        content = (
            "vendor_id,license,company,kind,limit,key_flag,registration\n"
            "cp_import_csv_001,91440300IMPORTCSV1,CSV映射企业,supplier,2500000,是,存续\n"
        )
        response = self.client.post(
            "/api/v1/counterparties/imports/precheck",
            headers=self.manager,
            json={
                "import_key": "CP-IMPORT-CSV-001", "file_name": "customer-master.csv", "file_format": "csv",
                "content": content, "duplicate_strategy": "reject",
                "field_mapping": {
                    "vendor_id": "counterparty_id", "license": "credit_code", "company": "name",
                    "kind": "counterparty_type", "limit": "requested_limit", "key_flag": "is_key_counterparty",
                    "registration": "external.registration_status",
                },
                "reason": "校验客户 CSV 字段映射配置",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        batch = response.json()
        self.assertEqual((batch["status"], batch["create_count"], batch["row_receipts"][0]["row_number"]), ("prechecked", 1, 2))
        limit_metric = next(item for item in batch["quality_report"]["field_metrics"] if item["target_field"] == "requested_limit")
        self.assertEqual(limit_metric["source_fields"], ["limit"])
        self.assertEqual(limit_metric["unit"], "CNY_yuan")
        self.assertEqual(limit_metric["detected_source_types"], ["string"])
        committed = self.commit(batch)
        self.assertEqual(committed.status_code, 200, committed.text)
        counterparty = self.client.get("/api/v1/counterparties/cp_import_csv_001", headers=self.risk).json()
        self.assertEqual(counterparty["requested_limit"], 2500000)
        self.assertTrue(counterparty["is_key_counterparty"])
        self.assertEqual(counterparty["external"]["registration_status"], "存续")

    def test_model_contract_import_targets_preserve_native_scales(self) -> None:
        from backend.decision_input_contract import describe_model_input

        paths = {
            "rd_ratio": ("tech_enterprise.rd_staff_ratio", 0.07),
            "revenue_yuan": ("tech_enterprise.main_business_revenue", 1234567.89),
            "audited": ("tech_enterprise.audited_financial_report", False),
            "debt_pct": ("corporate_profile.financial.debt_to_assets_pct", 70),
            "revenue_yi": ("corporate_profile.business.revenue_yi", 1.25),
            "complete": ("data_quality.internal_transaction_complete", True),
        }
        source = self.row("cp_import_contract_001", "91440300CONTRACT01")
        source.update({key:value for key,(_,value) in paths.items()})
        mapping = {key:describe_model_input({"field_path":path},{})["import_target"] for key,(path,_) in paths.items()}
        batch = self.precheck("CP-IMPORT-CONTRACT-001", [source], field_mapping=mapping)
        committed = self.commit(batch)
        self.assertEqual(committed.status_code, 200, committed.text)
        data = self.client.get("/api/v1/counterparties/cp_import_contract_001", headers=self.risk).json()
        for path,value in paths.values():
            with self.subTest(path=path):
                actual = data
                for part in path.split("."):
                    actual = actual[part]
                self.assertEqual(actual, value)
                self.assertEqual(type(actual), type(value))

    def test_duplicate_strategies_skip_and_update_are_explicit(self) -> None:
        existing = self.row("cp_supplier_low_001", "91440300MA5STABLE1")
        existing["name"] = "不应覆盖的名称"
        skip = self.precheck("CP-IMPORT-SKIP-001", [existing], duplicate_strategy="skip")
        self.assertEqual((skip["skip_count"], skip["row_receipts"][0]["action"]), (1, "skip"))
        self.assertEqual(self.commit(skip).status_code, 200)
        unchanged = self.client.get("/api/v1/counterparties/cp_supplier_low_001", headers=self.risk).json()
        self.assertNotEqual(unchanged["name"], "不应覆盖的名称")

        existing["name"] = "批量更新后的稳健电子"
        existing["current_limit"] = 880000
        update = self.precheck("CP-IMPORT-UPDATE-001", [existing], duplicate_strategy="update")
        self.assertEqual(update["update_count"], 1)
        committed = self.commit(update)
        self.assertEqual(committed.status_code, 200, committed.text)
        changed = self.client.get("/api/v1/counterparties/cp_supplier_low_001", headers=self.risk).json()
        self.assertEqual((changed["name"], changed["current_limit"]), ("批量更新后的稳健电子", 880000))
        self.assertEqual(changed["source_type"], "batch_import")

    def test_stale_precheck_rolls_back_the_entire_batch(self) -> None:
        update = self.row("cp_supplier_low_001", "91440300MA5STABLE1")
        update["current_limit"] = 770000
        batch = self.precheck(
            "CP-IMPORT-STALE-001",
            [self.row("cp_import_atomic_001", "91440300IMPORTATOM1"), update],
            duplicate_strategy="update",
        )
        with database.SessionLocal() as session:
            existing = session.scalars(select(CounterpartyRecord).where(
                CounterpartyRecord.tenant_id == "tenant-demo-hengxin",
                CounterpartyRecord.counterparty_id == "cp_supplier_low_001",
            )).one()
            existing.current_limit = 660000
            session.commit()

        response = self.commit(batch)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "COUNTERPARTY_IMPORT_STALE")
        self.assertEqual(self.client.get("/api/v1/counterparties/cp_import_atomic_001", headers=self.risk).status_code, 404)
        with database.SessionLocal() as session:
            persisted = session.get(CounterpartyImportBatchRecord, batch["id"])
            self.assertEqual(persisted.status, "prechecked")

    def test_preview_tampering_is_detected_before_any_write(self) -> None:
        batch = self.precheck("CP-IMPORT-TAMPER-001", [self.row()])
        with database.SessionLocal() as session:
            record = session.get(CounterpartyImportBatchRecord, batch["id"])
            rows = deepcopy(record.normalized_rows_json)
            rows[0]["name"] = "数据库篡改后的名称"
            record.normalized_rows_json = rows
            session.commit()
        response = self.commit(batch, expected_row_version=batch["row_version"] + 1)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "COUNTERPARTY_IMPORT_PREVIEW_TAMPERED")

    def test_permissions_and_tenant_isolation_apply_to_batches(self) -> None:
        denied = self.client.post(
            "/api/v1/counterparties/imports/precheck", headers=self.risk,
            json=self.payload("CP-IMPORT-SCOPE-001", [self.row()]),
        )
        self.assertEqual(denied.status_code, 403, denied.text)
        hidden_from_client = self.client.get("/api/v1/counterparties/imports", headers=self.client_headers)
        self.assertEqual(hidden_from_client.status_code, 403, hidden_from_client.text)
        self.assertEqual(self.client.get("/api/v1/counterparties/imports", headers=self.risk).status_code, 200)
        primary = self.precheck("CP-IMPORT-SCOPE-001", [self.row()])

        admin_payload = self.payload(
            "CP-IMPORT-SCOPE-001", [self.row("cp_import_admin_001", "91440300IMPORTADM1")]
        )
        alternate = self.client.post("/api/v1/counterparties/imports/precheck", headers=self.admin, json=admin_payload)
        self.assertEqual(alternate.status_code, 201, alternate.text)
        self.assertNotEqual(primary["tenant_id"], alternate.json()["tenant_id"])
        self.assertEqual(
            self.client.get(f"/api/v1/counterparties/imports/{alternate.json()['id']}", headers=self.manager).status_code,
            404,
        )
        page = self.client.get("/api/v1/counterparties/imports", headers=self.manager)
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(page.json()["total"], 1)
        self.assertEqual(page.json()["items"][0]["id"], primary["id"])

    def test_import_contract_exposes_versioned_field_purpose_units_and_gate(self) -> None:
        response = self.client.get("/api/v1/counterparties/import-contract", headers=self.risk)
        self.assertEqual(response.status_code, 200, response.text)
        contract = response.json()
        self.assertEqual(contract["contract_version"], "counterparty-master-v1")
        self.assertEqual(contract["commit_mode"], "atomic_all_or_nothing")
        self.assertEqual(contract["quality_gate"]["max_invalid_rate"], 0)
        self.assertEqual(len(contract["contract_hash"]), 64)
        fields = {item["target_field"]: item for item in contract["fields"]}
        self.assertTrue(fields["credit_code"]["required"])
        self.assertEqual(fields["counterparty_type"]["enum_values"], ["supplier", "customer"])
        self.assertEqual(fields["requested_limit"]["unit"], "CNY_yuan")
        self.assertEqual(fields["current_payment_term_days"]["unit"], "day")
        denied = self.client.get("/api/v1/counterparties/import-contract", headers=self.client_headers)
        self.assertEqual(denied.status_code, 403)

    def test_optional_field_completeness_only_counts_customer_source_values(self) -> None:
        row = {
            "id": "cp_import_minimal_001",
            "credit_code": "91440300IMPORTMIN1",
            "name": "最小字段导入企业",
            "counterparty_type": "supplier",
            "external": {},
        }
        batch = self.precheck("CP-IMPORT-MINIMAL-001", [row])
        metrics = {
            item["target_field"]: item
            for item in batch["quality_report"]["field_metrics"]
        }

        self.assertEqual(metrics["requested_limit"]["populated_rows"], 0)
        self.assertEqual(metrics["requested_limit"]["completeness_rate"], 0)
        self.assertEqual(metrics["financial"]["populated_rows"], 0)
        self.assertEqual(metrics["external"]["populated_rows"], 0)
        self.assertEqual(metrics["external"]["source_fields"], ["external"])
        self.assertEqual(batch["quality_report"]["required_value_coverage_rate"], 1)
        self.assertTrue(batch["quality_report"]["gate"]["passed"])

    def test_mapping_templates_are_versioned_audited_and_tenant_scoped(self) -> None:
        payload = {
            "template_key": "ERP-SUPPLIER-V1",
            "name": "ERP 供应商主数据映射",
            "file_format": "csv",
            "mapping": {"vendor_id": "counterparty_id", "company": "name", "license": "credit_code"},
            "description": "用于 ERP 供应商主数据首批迁移",
            "reason": "建立已核验的 ERP 字段映射模板",
        }
        created = self.client.post(
            "/api/v1/counterparties/import-mapping-templates", headers=self.manager, json=payload
        )
        self.assertEqual(created.status_code, 201, created.text)
        template = created.json()
        self.assertEqual((template["status"], template["row_version"]), ("active", 1))
        self.assertEqual(len(template["mapping_hash"]), 64)

        visible = self.client.get("/api/v1/counterparties/import-mapping-templates", headers=self.risk)
        self.assertEqual(visible.status_code, 200, visible.text)
        self.assertEqual(visible.json()[0]["template_key"], payload["template_key"])
        self.assertEqual(
            self.client.get("/api/v1/counterparties/import-mapping-templates", headers=self.client_headers).status_code,
            403,
        )

        updated = self.client.patch(
            f"/api/v1/counterparties/import-mapping-templates/{template['id']}",
            headers=self.manager,
            json={
                "mapping": {**payload["mapping"], "amount": "requested_limit"},
                "description": "用于 ERP 供应商主数据首批迁移及额度转换",
                "expected_row_version": template["row_version"],
                "reason": "补充申请额度字段并完成业务确认",
            },
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["row_version"], 2)
        conflict = self.client.patch(
            f"/api/v1/counterparties/import-mapping-templates/{template['id']}",
            headers=self.manager,
            json={"name": "过期版本更新", "expected_row_version": 1, "reason": "模拟并发版本冲突测试"},
        )
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(conflict.json()["detail"]["code"], "COUNTERPARTY_MAPPING_VERSION_CONFLICT")

        archived = self.client.post(
            f"/api/v1/counterparties/import-mapping-templates/{template['id']}/archive",
            headers=self.manager,
            json={"expected_row_version": 2, "reason": "ERP 接口字段版本下线后归档"},
        )
        self.assertEqual(archived.status_code, 200, archived.text)
        self.assertEqual(archived.json()["status"], "archived")
        self.assertEqual(self.client.get(
            "/api/v1/counterparties/import-mapping-templates", headers=self.manager
        ).json(), [])
        self.assertEqual(len(self.client.get(
            "/api/v1/counterparties/import-mapping-templates?status=archived", headers=self.manager
        ).json()), 1)

        other_tenant = self.client.post(
            "/api/v1/counterparties/import-mapping-templates", headers=self.admin, json=payload
        )
        self.assertEqual(other_tenant.status_code, 201, other_tenant.text)
        self.assertNotEqual(other_tenant.json()["tenant_id"], template["tenant_id"])
        with database.SessionLocal() as session:
            events = session.scalars(
                select(AuditEventRecord).where(
                    AuditEventRecord.aggregate_id == "tenant-demo-hengxin:ERP-SUPPLIER-V1"
                ).order_by(AuditEventRecord.created_at)
            ).all()
            self.assertEqual([event.event_type for event in events], [
                "counterparty_import_mapping_created",
                "counterparty_import_mapping_updated",
                "counterparty_import_mapping_archived",
            ])


if __name__ == "__main__":
    unittest.main()
