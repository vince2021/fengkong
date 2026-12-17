from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, inspect, JSON, text, Text, String
from sqlalchemy.orm import Session

from backend.database import Base
from backend.db_models import (
    ModelChangeRecord, ModelValidationReportIssuanceRecord, NotificationRecord,
    TenantNotificationChannelRecord, TenantNotificationDeliveryRecord,
)
from backend.notification_delivery_repository import NotificationDeliveryRepository
from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
from backend.model_validation_signing import Ed25519Signer
from backend.repository import content_hash
from backend.storage import LocalObjectStorage
from backend.tenant_registry import seed_development_tenant_registry
from scripts.check_schema import check_database


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PREVIOUS = "20260927_0114"


def migration_config(path: Path) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    return config


class SchemaBaselineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template_directory = TemporaryDirectory()
        cls.addClassCleanup(cls.template_directory.cleanup)
        cls.template = Path(cls.template_directory.name) / "previous.db"
        with patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{cls.template}"}):
            command.upgrade(migration_config(cls.template), PREVIOUS)

    def setUp(self) -> None:
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "test.db"
        shutil.copyfile(self.template, self.path)
        self.url = f"sqlite:///{self.path}"
        self.engine = create_engine(self.url)
        self.addCleanup(self.engine.dispose)
        self.config = migration_config(self.path)

    def _upgrade(self) -> None:
        with patch.dict(os.environ, {"DATABASE_URL": self.url}):
            command.upgrade(self.config, "head")

    def _downgrade(self) -> None:
        with patch.dict(os.environ, {"DATABASE_URL": self.url}):
            command.downgrade(self.config, PREVIOUS)

    def _change(self, session: Session, evidence: dict | None = None) -> ModelChangeRecord:
        record = ModelChangeRecord(
            id=str(uuid4()), template_key="general", base_version="v1", candidate_version="v2",
            status="draft", config_json={"version": "v2"}, validation_json={"config_hash": "c" * 64},
            impact_json={}, comparison_evidence_json={}, change_reason="Schema baseline regression",
            created_by="maker", created_by_name="Maker", entity_type="model",
            supervised_validation_evidence_json=evidence or {},
            supervised_validation_binding_hash=content_hash(evidence) if evidence else None,
        )
        session.add(record)
        session.commit()
        return record

    def _snapshot(self) -> list:
        with self.engine.connect() as connection:
            return connection.execute(text(
                "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
            )).all()

    def _outbox(self, session: Session) -> TenantNotificationDeliveryRecord:
        seed_development_tenant_registry(session)
        channel = TenantNotificationChannelRecord(
            id=str(uuid4()), tenant_id="tenant-demo-hengxin", name="Migration notification channel",
            endpoint_url="sandbox://migration", secret_reference="env:MIGRATION_WEBHOOK_SECRET",
            created_by="maker", created_by_name="Maker",
        )
        notification = NotificationRecord(
            id=str(uuid4()), tenant_id=channel.tenant_id, recipient_role="risk_manager",
            category="migration_test", level="test", severity="warning", title="Migration test",
            message="Frozen payload", dedup_key=str(uuid4()),
        )
        session.add_all([channel, notification])
        session.flush()
        record = NotificationDeliveryRepository(session)._create_delivery(channel, notification, "maker", datetime.now(timezone.utc))
        session.commit()
        return record

    @staticmethod
    def _indexes(inspector, table: str) -> dict:
        return {
            item["name"]: {**item, "dialect_options": {
                key: str(value) for key, value in item.get("dialect_options", {}).items()
            }} for item in inspector.get_indexes(table)
        }

    @staticmethod
    def _constraints(items: list[dict]) -> list[str]:
        return sorted(json.dumps(item, sort_keys=True) for item in items)

    def test_upgrade_preserves_evidence_and_indexes_and_backfills_missing_evidence(self) -> None:
        inspector = inspect(self.engine)
        table_names = inspector.get_table_names()
        old_indexes = {table: self._indexes(inspector, table) for table in table_names}
        old_foreign_keys = {table: self._constraints(inspector.get_foreign_keys(table)) for table in table_names}
        old_uniques = {table: self._constraints(inspector.get_unique_constraints(table)) for table in table_names}
        old_checks = {table: self._constraints(inspector.get_check_constraints(table)) for table in table_names}
        with Session(self.engine) as session:
            # A historical-schema fixture must not use the current Tenant ORM.
            self.assertEqual(session.execute(text(
                "SELECT COUNT(*) FROM tenants WHERE id = 'tenant-demo-hengxin'"
            )).scalar(), 1)
            change = self._change(session)
            package = {"schema_version": "legacy-test", "frozen": [1, 2, 3]}
            session.add(ModelValidationReportIssuanceRecord(
                id="legacy-issuance", tenant_id="tenant-demo-hengxin", model_change_id=change.id,
                report_template_version="v1", report_hash="r" * 64, evidence_binding_hash="e" * 64,
                package_json=package, package_hash=content_hash(package), signature="s" * 64,
                issued_by="validator", issued_by_name="Validator", issued_at=datetime.now(timezone.utc),
            ))
            session.commit()
            session.execute(text("UPDATE model_changes SET supervised_validation_evidence_json = NULL"))
            session.commit()
            change_id = change.id
        self._upgrade()
        with Session(self.engine) as session:
            migrated = session.get(ModelValidationReportIssuanceRecord, "legacy-issuance")
            self.assertEqual(migrated.package_json, package)
            self.assertEqual(migrated.package_hash, content_hash(package))
            self.assertEqual(migrated.signature, "s" * 64)
            self.assertEqual(session.get(ModelChangeRecord, change_id).supervised_validation_evidence_json, {})
        inspector = inspect(self.engine)
        self.assertEqual(set(inspector.get_table_names()), set(table_names) | {"tenant_decision_input_policy_changes", "decision_job_items"})
        for table in table_names:
            with self.subTest(table=table):
                indexes = self._indexes(inspector, table)
                for name, index in old_indexes[table].items():
                    self.assertEqual(indexes[name], index)
                current_foreign_keys = self._constraints(inspector.get_foreign_keys(table))
                current_uniques = self._constraints(inspector.get_unique_constraints(table))
                self.assertTrue(set(old_foreign_keys[table]).issubset(current_foreign_keys))
                self.assertTrue(set(old_uniques[table]).issubset(current_uniques))
                self.assertEqual(self._constraints(inspector.get_check_constraints(table)), old_checks[table])
        approval_foreign_keys = {item["name"] for item in inspector.get_foreign_keys("approval_cases")}
        decision_uniques = {item["name"] for item in inspector.get_unique_constraints("decision_executions")}
        self.assertIn("fk_approval_case_tenant_decision_execution", approval_foreign_keys)
        self.assertIn("uq_decision_execution_tenant_id", decision_uniques)
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text("PRAGMA integrity_check")).scalar(), "ok")
            self.assertEqual(connection.execute(text("PRAGMA foreign_key_check")).all(), [])
        self.assertTrue(check_database(self.url)["passed"])

    def test_batch_item_migration_preserves_legacy_job_and_blocks_lossy_downgrade(self):
        from backend.db_models import DecisionJobRecord, DecisionJobItemRecord
        with patch.dict(os.environ, {"DATABASE_URL": self.url}):
            command.upgrade(self.config, "20261027_0125")
        with Session(self.engine) as session:
            # Use only historical columns; today's ORM includes later ownership
            # fields which must not exist at revision 0125.
            session.execute(text("""INSERT INTO decision_jobs
                (id, job_key, request_hash, tenant_id, client_id, status,
                 total_count, succeeded_count, failed_count, request_json,
                 asset_snapshot_json, assets_hash, callback_json, results_json,
                 failures_json, created_by, created_by_name, row_version)
                VALUES ('legacy-batch', 'LEGACY-BATCH', :request_hash,
                 'tenant-demo-hengxin', 'test', 'running', 1, 0, 0, '{}', '{}',
                 :assets_hash, '{}', '[]', '[]', 'test', 'Test', 1)"""),
                {"request_hash": "a" * 64, "assets_hash": "b" * 64})
            session.commit()
        self._upgrade()
        with Session(self.engine) as session:
            legacy = session.get(DecisionJobRecord, "legacy-batch")
            self.assertEqual(legacy.status, "running")
            self.assertEqual(legacy.execution_generation, 0)
            self.assertIsNone(legacy.execution_token)
            self.assertIsNone(legacy.execution_owner)
            self.assertIsNone(legacy.execution_lease_expires_at)
            self.assertEqual(session.execute(text("SELECT COUNT(*) FROM decision_job_items")).scalar(), 0)
            session.add(DecisionJobItemRecord(
                job_id="legacy-batch", item_index=0, tenant_id="tenant-demo-hengxin",
                request_id="legacy-item", request_hash="a" * 64, assets_hash="b" * 64,
                status="pending", result_json={}, failure_json={},
            ))
            session.commit()
        before = self._snapshot()
        with patch.dict(os.environ, {"DATABASE_URL": self.url}):
            with self.assertRaisesRegex(RuntimeError, "batch item evidence"):
                command.downgrade(self.config, "20261027_0125")
        self.assertEqual(self._snapshot(), before)
        self.assertTrue(check_database(self.url)["passed"])

        # Even an orphaned positive item generation is evidence which revision
        # 0127 must preserve, independently of the older journal guard.
        for owner_on_job in (False, True):
            with Session(self.engine) as session:
                session.get(DecisionJobItemRecord, ("legacy-batch", 0)).execution_generation = 1
                if owner_on_job:
                    job = session.get(DecisionJobRecord, "legacy-batch")
                    job.execution_generation = 1
                    job.execution_token = "preserved-owner-token"
                    job.execution_owner = "test-owner"
                    job.execution_lease_expires_at = datetime.now(timezone.utc)
                session.commit()
            before = self._snapshot()
            for target in ("20261110_0126", PREVIOUS):
                with self.subTest(owner_on_job=owner_on_job, target=target):
                    with patch.dict(os.environ, {"DATABASE_URL": self.url}):
                        with self.assertRaisesRegex(RuntimeError, "execution ownership evidence"):
                            command.downgrade(self.config, target)
                    self.assertEqual(self._snapshot(), before)
                    self.assertTrue(check_database(self.url)["passed"])

    def test_upgrade_downgrade_and_reupgrade_pass_standard_gate(self) -> None:
        self._upgrade()
        with patch.dict(os.environ, {"DATABASE_URL": self.url}):
            command.check(self.config)
        self.assertTrue(check_database(self.url)["passed"])
        self._downgrade()
        columns = {item["name"]: item for item in inspect(self.engine).get_columns("model_validation_report_issuances")}
        self.assertIsInstance(columns["signature"]["type"], String)
        self.assertEqual(columns["signature"]["type"].length, 64)
        evidence = next(item for item in inspect(self.engine).get_columns("model_changes")
                        if item["name"] == "supervised_validation_evidence_json")
        self.assertTrue(evidence["nullable"])
        self.assertFalse(check_database(self.url)["passed"])
        self._upgrade()
        self.assertTrue(check_database(self.url)["passed"])

    def test_tenant_input_policy_backfill_and_lossy_downgrade_guard(self) -> None:
        from backend.decision_input_policy import DEFAULT_POLICY, decision_input_policy_hash
        from backend.db_models import TenantRecord

        self._upgrade()
        with Session(self.engine) as session:
            tenant = session.get(TenantRecord, "tenant-demo-hengxin")
            self.assertEqual(tenant.decision_input_policy_json, DEFAULT_POLICY)
            self.assertEqual(tenant.decision_input_policy_hash, decision_input_policy_hash(DEFAULT_POLICY))
            self.assertEqual(tenant.decision_input_policy_version, 1)
            tenant.decision_input_policy_json = {**DEFAULT_POLICY, "default_mode": "required"}
            tenant.decision_input_policy_hash = decision_input_policy_hash(tenant.decision_input_policy_json)
            tenant.decision_input_policy_version = 2
            session.commit()
        before = self._snapshot()
        with patch.dict(os.environ, {"DATABASE_URL": self.url}), self.assertRaisesRegex(RuntimeError, "governed decision"):
            command.downgrade(self.config, PREVIOUS)
        self.assertEqual(before, self._snapshot())
        self.assertTrue(check_database(self.url)["passed"])

    def test_real_ed25519_issuance_on_migrated_schema_blocks_lossy_downgrade(self) -> None:
        self._upgrade()
        with Session(self.engine) as session:
            seed_development_tenant_registry(session)
            evidence = {
                "tenant_id": "tenant-demo-hengxin", "evaluation_id": "schema-evaluation",
                "report_hash": "r" * 64, "report_template_version": "supervised-model-validation-v2",
                "evidence_level": "supervised",
                "independent_validation": {"status": "approved", "risk_level": "medium", "attachments": []},
            }
            change = self._change(session, evidence)
            signer = Ed25519Signer(Ed25519PrivateKey.generate().private_bytes_raw(), "schema-test-key")
            repository = ModelValidationIssuanceRepository(session, LocalObjectStorage(self.directory.name), signer=signer)
            issued = repository.issue("tenant-demo-hengxin", change.id, "validator", "Validator")
            self.assertTrue(issued["signature_valid"])
            self.assertEqual(len(issued["signature"]), 88)
            snapshot = self._snapshot()
            with self.assertRaisesRegex(RuntimeError, "longer than 64"):
                self._downgrade()
            self.assertEqual(self._snapshot(), snapshot)
            self.assertTrue(check_database(self.url)["passed"])
            session.expire_all()
            self.assertTrue(repository.offline_package("tenant-demo-hengxin", issued["id"])["verification"]["signature_valid"])

    def test_gate_detects_index_drift_without_modifying_database(self) -> None:
        self._upgrade()
        with self.engine.begin() as connection:
            connection.execute(text("DROP INDEX ix_model_risk_review_assignments_created_at"))
        before = sha256(self.path.read_bytes()).hexdigest()
        report = check_database(self.url)
        self.assertTrue(report["at_head"])
        self.assertFalse(report["passed"])
        self.assertEqual(report["difference_count"], 1)
        self.assertEqual(report["differences"][0]["name"], "ix_model_risk_review_assignments_created_at")
        self.assertEqual(sha256(self.path.read_bytes()).hexdigest(), before)

    def test_gate_detects_type_nullability_and_cyclic_foreign_key_drift(self) -> None:
        self._upgrade()
        with self.engine.begin() as connection:
            operations = Operations(MigrationContext.configure(connection))
            with operations.batch_alter_table("model_changes") as batch:
                batch.drop_constraint("fk_model_change_scorecard_validation_run", type_="foreignkey")
                batch.alter_column("supervised_validation_evidence_json", existing_type=JSON(), nullable=True)
            with operations.batch_alter_table("model_validation_report_issuances") as batch:
                batch.alter_column("signature", existing_type=Text(), type_=String(64), existing_nullable=False)
        report = check_database(self.url)
        self.assertFalse(report["passed"])
        self.assertEqual({item["operation"] for item in report["differences"]},
                         {"add_fk", "modify_type", "modify_nullable"})
        foreign_key = next(item for item in report["differences"] if item["operation"] == "add_fk")
        self.assertEqual(foreign_key["table"], "model_changes")
        self.assertEqual(foreign_key["targets"], ["scorecard_development_runs.id"])

    def test_gate_rejects_unversioned_orm_database_and_missing_targets(self) -> None:
        path = Path(self.directory.name) / "unversioned.db"
        engine = create_engine(f"sqlite:///{path}")
        try:
            Base.metadata.create_all(engine)
            report = check_database(f"sqlite:///{path}")
            self.assertEqual(report["difference_count"], 0)
            self.assertEqual(report["current_heads"], [])
            self.assertFalse(report["passed"])
            self.assertNotIn("alembic_version", inspect(engine).get_table_names())
        finally:
            engine.dispose()
        missing = Path(self.directory.name) / "missing.db"
        with self.assertRaises(FileNotFoundError):
            check_database(f"sqlite:///{missing}")
        self.assertFalse(missing.exists())

    def test_cli_fails_closed_and_does_not_print_credentials(self) -> None:
        environment = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
        command_line = [sys.executable, "-m", "scripts.check_schema"]
        missing = subprocess.run(command_line, cwd=PROJECT_ROOT, env=environment, capture_output=True, text=True, timeout=30)
        self.assertEqual(missing.returncode, 2)
        invalid = subprocess.run(command_line, cwd=PROJECT_ROOT, env={**environment, "DATABASE_URL": "postgresql+unknown://login:private-password@example.invalid/db"}, capture_output=True, text=True, timeout=30)
        self.assertEqual(invalid.returncode, 2)
        self.assertFalse(json.loads(invalid.stdout)["passed"])
        self.assertNotIn("private-password", invalid.stdout + invalid.stderr)
        self.assertNotIn("example.invalid", invalid.stdout + invalid.stderr)
        self._upgrade()
        passed = subprocess.run(command_line, cwd=PROJECT_ROOT, env={**environment, "DATABASE_URL": self.url}, capture_output=True, text=True, timeout=30)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertTrue(json.loads(passed.stdout)["passed"])

    def test_notification_lease_upgrade_downgrade_preserves_frozen_outbox(self) -> None:
        self._upgrade()
        with Session(self.engine) as session:
            record = self._outbox(session)
            delivery_id = record.id
        with self.engine.connect() as connection:
            before = connection.execute(text(
                "SELECT id, payload_json, payload_hash, signature, channel_config_hash, idempotency_key "
                "FROM tenant_notification_deliveries"
            )).all()
        with patch.dict(os.environ, {"DATABASE_URL": self.url}):
            command.downgrade(self.config, "20260928_0115")
        columns = {item["name"] for item in inspect(self.engine).get_columns("tenant_notification_deliveries")}
        self.assertNotIn("lease_token", columns)
        with self.engine.connect() as connection:
            after = connection.execute(text(
                "SELECT id, payload_json, payload_hash, signature, channel_config_hash, idempotency_key "
                "FROM tenant_notification_deliveries"
            )).all()
        self.assertEqual(before, after)
        self._upgrade()
        with Session(self.engine) as session:
            record = session.get(TenantNotificationDeliveryRecord, delivery_id)
            self.assertIsNone(record.lease_token)
            self.assertIsNone(record.lease_expires_at)
        self.assertTrue(check_database(self.url)["passed"])

    def test_notification_lease_downgrade_rejects_unreconciled_claim_before_ddl(self) -> None:
        self._upgrade()
        with Session(self.engine) as session:
            record = self._outbox(session)
            record.lease_token = str(uuid4())
            record.lease_owner = "worker"
            record.lease_acquired_at = datetime.now(timezone.utc)
            record.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            session.commit()
            delivery_id, lease_token = record.id, record.lease_token
        before = self._snapshot()
        with patch.dict(os.environ, {"DATABASE_URL": self.url}), self.assertRaisesRegex(RuntimeError, "reconcile"):
            command.downgrade(self.config, "20260928_0115")
        self.assertEqual(before, self._snapshot())
        with Session(self.engine) as session:
            self.assertEqual(session.get(TenantNotificationDeliveryRecord, delivery_id).lease_token, lease_token)
        self.assertTrue(check_database(self.url)["passed"])


if __name__ == "__main__":
    unittest.main()
