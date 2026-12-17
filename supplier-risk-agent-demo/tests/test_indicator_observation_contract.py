from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

import backend.database as database
from backend.db_models import AuditEventRecord, EnterpriseIndicatorObservationRecord
from backend.main import app
from backend.repository import clear_persistent_data, content_hash
from backend.tenant_asset_repository import TenantAssetRepository
from scripts.seed_indicators import seed_from_pool_json
from tests.database_support import IsolatedTestDatabase
from tests.test_schema_baseline import migration_config


class IndicatorObservationContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database=IsolatedTestDatabase();cls.database.start();cls.client=TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.database.stop()

    def setUp(self):
        with database.SessionLocal() as session:
            clear_persistent_data(session);seed_from_pool_json(session)
        self.maker={"Authorization":"Bearer dev-manager"}
        self.reviewer={"Authorization":"Bearer dev-risk"}
        self.model_admin={"Authorization":"Bearer dev-model-admin"}
        self.payload={"counterparty_id":"cp_supplier_low_001","indicator_id":"eri_registration_years",
            "values":{"external.established_years":0},"evidence_reference":"独立核验的工商资料第1页",
            "as_of_date":datetime.now(timezone.utc).date().isoformat()}

    def create(self):
        response=self.client.post("/api/v1/indicator-observations",headers=self.maker,json=self.payload)
        self.assertEqual(response.status_code,201,response.text)
        return response.json()

    def review(self,row,decision="verify",headers=None):
        return self.client.post(f"/api/v1/indicator-observations/{row['id']}/review",headers=headers or self.reviewer,
            json={"expected_row_version":row["row_version"],"decision":decision,"comment":"核对固定指标定义与实际证据来源"})

    def test_new_evidence_freezes_exact_definition_and_independent_review_preserves_it(self):
        row=self.create()
        snapshot=row["definition_snapshot"]
        self.assertEqual(row["definition_snapshot_hash"],content_hash(snapshot))
        self.assertEqual(snapshot["config_hash"],content_hash(snapshot["definition"]))
        self.assertEqual(snapshot["entry_contract"]["field_path"],"external.established_years")
        self.assertEqual(row["values"],{"external.established_years":0})
        self.assertEqual(self.review(row,headers=self.maker).status_code,403)
        response=self.review(row)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["definition_snapshot"],snapshot)
        self.assertEqual(response.json()["definition_snapshot_hash"],row["definition_snapshot_hash"])
        with database.SessionLocal() as session:
            events=list(session.scalars(select(AuditEventRecord).where(AuditEventRecord.aggregate_id==row["id"])))
            self.assertEqual(len(events),2)
            self.assertTrue(all(event.payload["definition_snapshot_hash"]==row["definition_snapshot_hash"] for event in events))

    def test_definition_drift_blocks_verification_and_old_form_bypass_but_rejection_remains_available(self):
        row=self.create()
        bound=self.client.post("/api/v1/tenant-assets/bindings",headers=self.model_admin,json={
            "asset_type":"indicator","asset_code":self.payload["indicator_id"],"allow_tenant_override":True,
            "reason":"核对证据提交后指标口径变化"})
        self.assertEqual(bound.status_code,201,bound.text)
        with database.SessionLocal() as session:
            definition=TenantAssetRepository(session).resolve("tenant-demo-hengxin","indicator",self.payload["indicator_id"])["config"]
        definition=deepcopy(definition);definition["field_path"]="external.stage195_years"
        created=self.client.post("/api/v1/tenant-assets/overrides",headers=self.model_admin,json={
            "asset_type":"indicator","asset_code":self.payload["indicator_id"],"config":definition,"reason":"固定新输入路径避免误用旧证据"})
        self.assertEqual(created.status_code,201,created.text)
        candidate=created.json()
        submitted=self.client.post(f"/api/v1/tenant-assets/overrides/{candidate['id']}/submit",headers=self.model_admin,
            json={"expected_row_version":candidate["row_version"],"reason":"提交新口径独立复核"})
        self.assertEqual(submitted.status_code,200,submitted.text)
        published=self.client.post(f"/api/v1/tenant-assets/overrides/{candidate['id']}/review",headers=self.reviewer,
            json={"expected_row_version":submitted.json()["row_version"],"decision":"approve","comment":"已核对新口径和版本固定"})
        self.assertEqual(published.status_code,200,published.text)
        rejected=self.review(row)
        self.assertEqual(rejected.status_code,409,rejected.text)
        self.assertEqual(rejected.json()["detail"]["code"],"OBSERVATION_DEFINITION_UNSUPPORTED")
        bypass=self.client.post("/api/v1/indicator-observations",headers=self.maker,json=self.payload)
        self.assertEqual(bypass.status_code,409,bypass.text)
        with database.SessionLocal() as session:
            record=session.get(EnterpriseIndicatorObservationRecord,row["id"])
            self.assertEqual((record.status,record.row_version), ("pending_review",row["row_version"]))
            self.assertEqual(record.definition_snapshot_hash,row["definition_snapshot_hash"])
        response=self.review(row,"reject")
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["status"],"rejected")

    def test_unversioned_or_tampered_evidence_cannot_be_verified_or_repaired_in_place(self):
        for case in ("unversioned","snapshot","values"):
            with self.subTest(case=case):
                row=self.create()
                with database.SessionLocal() as session:
                    record=session.get(EnterpriseIndicatorObservationRecord,row["id"])
                    if case=="unversioned":
                        record.definition_snapshot_json=None;record.definition_snapshot_hash=None
                    elif case=="snapshot":
                        record.definition_snapshot_json={**record.definition_snapshot_json,"config_hash":"wrong"}
                    else:
                        record.values_json={"external.established_years":100}
                    session.commit()
                    row["row_version"]=record.row_version
                response=self.review(row)
                self.assertEqual(response.status_code,409,response.text)
                self.assertIn(response.json()["detail"]["code"],{
                    "OBSERVATION_DEFINITION_UNVERSIONED","OBSERVATION_DEFINITION_INTEGRITY_FAILED","OBSERVATION_VALUES_INTEGRITY_FAILED"})
                self.assertEqual(self.review(row,"reject").status_code,200)


class IndicatorObservationDefinitionMigrationTest(unittest.TestCase):
    def test_upgrade_preserves_unversioned_history_and_blocks_lossy_downgrade(self):
        from sqlalchemy import create_engine
        from scripts.seed_counterparties import seed_development_counterparties
        from backend.tenant_registry import seed_development_tenant_registry
        from sqlalchemy.orm import Session
        with TemporaryDirectory() as directory:
            path=Path(directory)/"migration.db"
            config=migration_config(path)
            url=f"sqlite:///{path}"
            with patch.dict(os.environ,{"DATABASE_URL":url}):
                command.upgrade(config,"20261010_0122")
            engine=create_engine(url)
            try:
                with Session(engine) as session:
                    seed_development_tenant_registry(session)
                    seed_development_counterparties(session)
                with engine.begin() as connection:
                    connection.execute(text("""INSERT INTO enterprise_indicator_observations
                        (id,tenant_id,counterparty_id,indicator_id,indicator_name,values_json,values_hash,evidence_reference,
                         observed_at,status,created_by,created_by_name,row_version)
                        VALUES ('legacy-observation','tenant-demo-hengxin','cp_supplier_low_001','eri_registration_years',
                            '历史记录',:values,'legacy-hash','legacy-source','2026-10-10',
                            'verified','maker','Maker',1)"""),{"values":'{"external.established_years":0}'})
                def indexes():
                    return [{**item,"dialect_options":{key:str(value) for key,value in item.get("dialect_options",{}).items()}}
                        for item in inspect(engine).get_indexes("enterprise_indicator_observations")]
                previous_indexes=indexes()
                with patch.dict(os.environ,{"DATABASE_URL":url}):
                    command.upgrade(config,"head")
                with engine.connect() as connection:
                    row=connection.execute(text("SELECT definition_snapshot_json,definition_snapshot_hash,values_json,values_hash,status,row_version FROM enterprise_indicator_observations")).one()
                    self.assertEqual(tuple(row), (None,None,'{"external.established_years":0}','legacy-hash','verified',1))
                self.assertEqual(indexes(),previous_indexes)
                with patch.dict(os.environ,{"DATABASE_URL":url}):
                    command.downgrade(config,"20261010_0122")
                    command.upgrade(config,"head")
                with engine.begin() as connection:
                    connection.execute(text("UPDATE enterprise_indicator_observations SET definition_snapshot_json=:snapshot,definition_snapshot_hash='frozen'"),{"snapshot":json.dumps({"submitted":"fixed"})})
                with patch.dict(os.environ,{"DATABASE_URL":url}), self.assertRaisesRegex(RuntimeError,"definition evidence"):
                    command.downgrade(config,"20261010_0122")
                with engine.connect() as connection:
                    self.assertEqual(connection.execute(text("SELECT definition_snapshot_hash FROM enterprise_indicator_observations")).scalar(),"frozen")
                    self.assertEqual(connection.execute(text("PRAGMA foreign_key_check")).all(),[])
            finally:
                engine.dispose()
