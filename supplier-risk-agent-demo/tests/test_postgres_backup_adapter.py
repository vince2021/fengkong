"""Explicit opt-in, disposable PostgreSQL + local objects, never customer proof."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from contextlib import contextmanager
import sys

import httpx
import pytest

if os.getenv("RUN_POSTGRES_BACKUP_TESTS") != "1":
    pytest.skip("PostgreSQL backup adapter is explicitly opt-in", allow_module_level=True)

from sqlalchemy import create_engine, text
from alembic.config import Config
from alembic.script import ScriptDirectory
import backend.database as database
from backend.db_models import ModelChangeRecord
from backend.model_validation_issuance_repository import ModelValidationIssuanceRepository
from backend.model_validation_signing import Ed25519Signer
from backend.storage import LocalObjectStorage
from backend.supervised_validation_attachment_repository import SupervisedValidationAttachmentRepository
from uuid import uuid4
from backend.tenant_registry import seed_development_tenant_registry
from scripts.seed_counterparties import seed_development_counterparties
from scripts.seed_indicators import seed_from_pool_json
from scripts.seed_rule_center import seed_all
from scripts import customer_postgres_backup_adapter as backup
from scripts import restored_business_probe as business
from scripts.intake_customer_evidence import INPUT_FILES, intake_customer_evidence
from scripts.oidc_browser_rehearsal import managed_process, reserve_socket, wait_for
from tests.test_postgres_business_regression import _assert_only_download_audits, _complete_credit_workflow, _database_snapshot, _decision_payload
from tests.test_evidence_storage import approved_evidence


@pytest.fixture(scope="module")
def source_fixture(tmp_path_factory):
    require = backup.require
    require(database.engine.dialect.name == "postgresql")
    with database.engine.connect() as connection:
        # A newly allocated source only; never clear a reused/user database.
        # Migrations legitimately seed registry/reference rows. Business rows
        # must be empty before this fixture is allowed to populate the source.
        for table in ("decision_executions", "approval_cases", "documents", "credit_facilities"):
            require(connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0)
    with database.SessionLocal() as session:
        seed_development_tenant_registry(session)
        seed_development_counterparties(session)
        seed_from_pool_json(session)
        seed_all(session=session)
    root = tmp_path_factory.mktemp("postgres-backup-source")
    objects = root / "source-objects"
    context = _complete_credit_workflow(objects)
    with _running_api(os.environ["DATABASE_URL"], objects, root, "evidence-source") as base:
        response = httpx.post(base + "/credit-reports", json={"case_id": context["case_id"]},
                              headers={"Authorization": "Bearer dev-risk"}, trust_env=False, timeout=30)
        require(response.status_code == 201)
        context["backup_report"] = response.json()
    with database.SessionLocal() as session:
        change = ModelChangeRecord(id=str(uuid4()), template_key="general", base_version="v1", candidate_version="v2",
            status="draft", config_json={}, validation_json={}, impact_json={}, comparison_evidence_json={},
            change_reason="本地附件备份验证", created_by="maker", created_by_name="合成制作者", entity_type="model")
        session.add(change)
        session.commit()
        attachments = SupervisedValidationAttachmentRepository(session, LocalObjectStorage(objects))
        item = attachments.upload(
            "tenant-demo-hengxin", change.id, "合成验证附件.pdf", "application/pdf", b"%PDF-1.7\nbackup-validation-fixture", "maker", "合成制作者")
        context["backup_attachment"] = attachments.update_scan("tenant-demo-hengxin", item["id"], item["row_version"],
            "passed", "synthetic-scanner", "仅合成扫描回写，不是真实恶意软件扫描", "scanner", "合成扫描器")
        approved_evidence(session, change, item)
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        signer = Ed25519Signer(Ed25519PrivateKey.generate().private_bytes_raw(), "synthetic-restore-258")
        context["backup_issuance"] = ModelValidationIssuanceRepository(session, LocalObjectStorage(objects), signer=signer).issue(
            "tenant-demo-hengxin", change.id, "synthetic-validator", "合成独立验证人")
    # The baseline advances only after explicitly checking capture's audit-only
    # delta; subsequent backup/negative tests must preserve that full baseline.
    return [root, objects, context, _database_snapshot(database.engine)]


def _configuration(tmp_path, source_fixture, target_value):
    _, objects, context, _ = source_fixture
    source = backup.make_url(os.environ["DATABASE_URL"])
    target = backup.make_url(target_value)
    engine = create_engine(target)
    try:
        with database.engine.connect() as connection: source_identity, _ = backup.identity(connection)
        with engine.connect() as connection: target_identity, _ = backup.identity(connection)
    finally:
        engine.dispose()
    project = Path(__file__).resolve().parents[1]
    alembic = Config(str(project / "alembic.ini"))
    alembic.set_main_option("script_location", str(project / "migrations"))
    migration_head = ScriptDirectory.from_config(alembic).get_current_head()
    assert migration_head
    config = {"config_version": "customer-postgres-backup-config-v1", "environment": "local-postgres-regression",
        "source_url_env": "SOURCE_PG_URL", "restore_url_env": "RESTORE_PG_URL", "source_identity": source_identity,
        "restore_identity": target_identity, "restore_target": {"host": "local-ephemeral", "database": target.database, "schema": "public"},
        "source_objects_path": str(objects), "restore_objects_path": str(tmp_path / "restored-objects"),
        "archive_path": str(tmp_path / "archive"), "migration_head": migration_head, "decision_request_id": context["decision_request_id"], "timeout_seconds": 120}
    env = {"SOURCE_PG_URL": os.environ["DATABASE_URL"], "RESTORE_PG_URL": target_value,
        "CUSTOMER_POSTGRES_BIN": os.environ["POSTGRES_TEST_BIN"], "CUSTOMER_EVIDENCE_TARGET": "rehearsal",
        "CUSTOMER_EVIDENCE_TENANT_ID": "tenant-demo-hengxin", "CUSTOMER_EXECUTION_ID": "backup-adapter-249",
        "CUSTOMER_BACKUP_RESTORE_AUTHORIZED": "backup-adapter-249"}
    return config, env


def _save(tmp_path, result):
    (tmp_path / "result.json").write_text(json.dumps(result, indent=2))


@contextmanager
def _running_api(url, objects, tmp_path, label):
    # Fresh process: no dependency override or import-time source DB binding.
    # This server and all writes below are local synthetic rehearsal only.
    environment = {key: value for key, value in os.environ.items() if key in ("PATH", "HOME", "TMPDIR", "TEMP", "TMP")}
    environment.update(DATABASE_URL=url, APP_ENV="development", AUTH_MODE="dev", AUTO_CREATE_SCHEMA="false",
                       STORAGE_BACKEND="local", LOCAL_STORAGE_PATH=str(objects))
    with reserve_socket() as sock, (tmp_path / (label + "-api.log")).open("x") as log:
        sock.listen(128)
        with managed_process([sys.executable, "-m", "uvicorn", "backend.main:app", "--fd", str(sock.fileno()), "--no-access-log"],
                             env=environment, log=log, pass_fds=(sock.fileno(),)) as process:
            base = "http://127.0.0.1:" + str(sock.getsockname()[1])
            wait_for(base + "/api/v1/health", process)
            yield base + "/api/v1"


def _assert_restored_api_writes(base, context, expected, tmp_path):
    """Explicitly authorized synthetic restored DB only, never production APIs."""
    manager = {"Authorization": "Bearer dev-manager"}
    risk = {"Authorization": "Bearer dev-risk"}
    path = "/credit-facilities/" + context["facility_id"]
    with httpx.Client(base_url=base + "/", trust_env=False, timeout=8, follow_redirects=False) as client:
        facility = client.get(path.lstrip("/"), headers=risk).json()
        draw_payload = {"transaction_ref": "RESTORED-HTTP-251-DRAW", "transaction_type": "drawdown", "amount": 1.25,
                        "expected_row_version": facility["row_version"], "reason": "仅隔离合成恢复库用信验收"}
        assert client.post((path + "/transactions").lstrip("/"), headers={"Authorization": "Bearer dev-client"}, json=draw_payload).status_code == 403
        draw = client.post((path + "/transactions").lstrip("/"), headers=manager, json=draw_payload)
        assert draw.status_code == 200 and not draw.json()["idempotent"]
        repeated = client.post((path + "/transactions").lstrip("/"), headers=manager, json=draw_payload)
        assert repeated.status_code == 200 and repeated.json()["idempotent"]
        assert repeated.json()["transaction"]["id"] == draw.json()["transaction"]["id"]
        stale = client.post((path + "/transactions").lstrip("/"), headers=manager, json={**draw_payload, "transaction_ref": "RESTORED-HTTP-251-STALE"})
        assert stale.status_code == 409
        overdraw = client.post((path + "/transactions").lstrip("/"), headers=manager,
                              json={**draw_payload, "transaction_ref": "RESTORED-HTTP-251-OVERDRAW", "amount": facility["approved_limit"] + 1,
                                    "expected_row_version": draw.json()["facility"]["row_version"]})
        assert overdraw.status_code == 422
        repay_payload = {"transaction_ref": "RESTORED-HTTP-251-REPAY", "transaction_type": "repayment", "amount": 0.25,
                         "expected_row_version": draw.json()["facility"]["row_version"], "reason": "仅隔离合成恢复库回款验收"}
        repayment = client.post((path + "/transactions").lstrip("/"), headers=manager, json=repay_payload)
        assert repayment.status_code == 200 and not repayment.json()["idempotent"]
        repeated = client.post((path + "/transactions").lstrip("/"), headers=manager, json=repay_payload)
        assert repeated.status_code == 200 and repeated.json()["idempotent"]
        assert repeated.json()["transaction"]["id"] == repayment.json()["transaction"]["id"]
        current = client.get(path.lstrip("/"), headers=risk).json()
        assert current["used_limit"] == 1 and current["available_limit"] == context["approved_limit"] - 1
        assert len(current["transactions"]) == 4 and current["row_version"] == facility["row_version"] + 2
        assert current["payment_term_days"] == context["payment_term_days"] and current["case_id"] == context["case_id"]
        request_id = "RESTORED-HTTP-251-DECISION"
        decision = client.post("decisions", headers={"Authorization": "Bearer dev-integration"}, json=_decision_payload(request_id))
        assert decision.status_code == 200 and decision.json()["decision"]["ok"]
        approval = {"counterparty_id": expected["counterparty_id"], "decision_request_id": request_id}
        first = client.post("approval-cases", headers=manager, json=approval)
        second = client.post("approval-cases", headers=manager, json=approval)
        assert first.status_code == second.status_code == 201
        assert not first.json()["idempotent"] and second.json()["idempotent"]
        assert first.json()["case_id"] == second.json()["case_id"]
    business._write_new(tmp_path / "synthetic-write-summary.json", {"purpose": "restored_api_synthetic_write_rehearsal", "passed": True,
        "evidence_scope": "local-synthetic-rehearsal", "release_authorized": False,
        "checks": dict.fromkeys(("drawdown", "repayment", "idempotency", "stale_version_denied", "overdraw_denied", "role_denied", "new_decision", "new_approval"), "passed")})


def test_real_snapshot_dump_restore_objects_and_fixed_decision_replay(tmp_path, source_fixture):
    config, env = _configuration(tmp_path, source_fixture, os.environ["POSTGRES_BACKUP_RESTORE_DATABASE_URL"])
    config_path = tmp_path / "backup-config.json"
    env["CUSTOMER_POSTGRES_BACKUP_CONFIG"] = str(config_path)
    config_path.write_text('{"restore_url_env":"SOURCE_PG_URL",' + json.dumps(config)[1:])
    with pytest.raises(json.JSONDecodeError):
        backup.load_config(env, rehearsal=True)
    assert not Path(config["archive_path"]).exists()
    assert not Path(config["restore_objects_path"]).exists()
    config_path.write_text(json.dumps(config))
    config = backup.load_config(env, rehearsal=True)
    context = source_fixture[2]
    selection = {"tenant_id": "tenant-demo-hengxin", "client_id": "platform-console", **{key: context[key] for key in business.SELECTION if key not in ("tenant_id", "client_id")}}
    with _running_api(env["SOURCE_PG_URL"], source_fixture[1], tmp_path, "source") as base:
        captured, expected = business.probe(base, token="dev-risk", selection=selection,
            credit_report_ids=[context["backup_report"]["id"]], validation_issuance_ids=[context["backup_issuance"]["id"]])
        business._write_new(tmp_path / "source-capture.json", captured)
        assert captured["passed"], captured
        business._write_new(tmp_path / "source-expectations.json", expected)
    source_after_capture = _database_snapshot(database.engine)
    document_ids = [item["id"] for item in expected["documents"]]
    attachment_ids = [context["backup_attachment"]["id"]]
    _assert_only_download_audits(source_fixture[3], source_after_capture, document_ids, attachment_ids=attachment_ids)
    source_fixture[3] = source_after_capture
    result = backup.run_backup(config, env, rehearsal=True)
    _save(tmp_path, result)
    assert result["passed"], result
    assert result["execution_id"] == env["CUSTOMER_EXECUTION_ID"]
    assert all(value == "passed" for value in result["checks"].values())
    elapsed = result["restore_observation"]["restore_verification_elapsed_ms"]
    assert type(elapsed) is int and elapsed > 0
    # Send the unmodified result through the actual strict intake path.
    input_dir = tmp_path / "intake-input"
    input_dir.mkdir(mode=0o700)
    raw = (tmp_path / "result.json").read_bytes()
    (input_dir / INPUT_FILES["backup"]).write_bytes(raw)
    for release_target in ("pilot", "production"):
        output_dir = tmp_path / f"intake-{release_target}"
        manifest = intake_customer_evidence(
            input_dir, output_dir, target=release_target, source="local-postgres-regression",
            commit_sha="local-rehearsal", tenant_id=env["CUSTOMER_EVIDENCE_TENANT_ID"],
            execution_id=env["CUSTOMER_EXECUTION_ID"], strict=True,
        )
        entry = next(item for item in manifest["entries"] if item["kind"] == "backup")
        assert manifest["status"] == entry["status"] == "invalid"
        assert "customer_evidence_scope_not_supported" in entry["errors"]
        assert entry["input_hash"] == hashlib.sha256(raw).hexdigest()
        assert {item.name for item in output_dir.iterdir()} == {"intake-manifest.json"}
    target = create_engine(env["RESTORE_PG_URL"])
    try:
        assert _database_snapshot(target) == source_fixture[3]
        with _running_api(env["RESTORE_PG_URL"], config["restore_objects_path"], tmp_path, "restored") as base:
            def verify(label, token="dev-risk"):
                report, _ = business.probe(base, token=token, expectation=expected, expected_hash=captured["expectation_hash"])
                business._write_new(tmp_path / (label + ".json"), report)
                return report
            assert verify("restored-api")["passed"]
            restored_after_probe = _database_snapshot(target)
            _assert_only_download_audits(source_fixture[3], restored_after_probe, document_ids, attachment_ids=attachment_ids)
            wrong_tenant = verify("wrong-tenant", "dev-integration-alt")
            assert not wrong_tenant["passed"] and wrong_tenant["checks"]["scope"] == "failed"
            assert _database_snapshot(target) == restored_after_probe
            # Change only the new synthetic recovered copy, preserve its bytes
            # and all source/archive files, then verify 404 and 409 protection.
            with target.connect() as connection:
                key = connection.scalar(text("SELECT object_key FROM documents WHERE id=:id"), {"id": expected["documents"][0]["id"]})
            recovered = Path(config["restore_objects_path"]) / key
            held = tmp_path / "held-synthetic-object"
            recovered.rename(held)
            try:
                missing = verify("missing-attachment")
                assert not missing["passed"] and missing["checks"]["document_downloads"] == "failed"
            finally:
                held.rename(recovered)
            content = recovered.read_bytes()
            recovered.write_bytes(b"x" * len(content))
            try:
                corrupt = verify("corrupt-attachment")
                assert not corrupt["passed"] and corrupt["checks"]["document_downloads"] == "failed"
            finally:
                recovered.write_bytes(content)
            assert _database_snapshot(target) == restored_after_probe
            assert verify("attachments-corrected")["passed"]
            _assert_only_download_audits(restored_after_probe, _database_snapshot(target), document_ids, attachment_ids=attachment_ids)
            # The reusable customer-facing probe now covers these failures,
            # including the precise successful ordinary-document audit before
            # a later report/validation download fails. Only recovered copies
            # are changed; source and archive remain intact.
            for table, key_column, item, stage in (
                    ("credit_reports", "object_key", context["backup_report"], "report_downloads"),
                    ("supervised_validation_attachments", "storage_key", context["backup_attachment"], "validation_attachment_downloads")):
                with target.connect() as connection:
                    key = connection.scalar(text(f"SELECT {key_column} FROM {table} WHERE id=:id"), {"id": item["id"]})
                recovered = Path(config["restore_objects_path"]) / key
                held = tmp_path / ("held-" + table)
                before = _database_snapshot(target)
                recovered.rename(held)
                try:
                    assert verify("missing-" + table)["checks"][stage] == "failed"
                finally:
                    held.rename(recovered)
                after = _database_snapshot(target)
                _assert_only_download_audits(before, after, document_ids)
                content = recovered.read_bytes()
                recovered.write_bytes(b"x" * len(content))
                try:
                    assert verify("corrupt-" + table)["checks"][stage] == "failed"
                finally:
                    recovered.write_bytes(content)
                _assert_only_download_audits(after, _database_snapshot(target), document_ids)
            for column, value, original in (("status", "revoked", "active"), ("scan_status", "rejected", "passed")):
                before = _database_snapshot(target)
                statement = text(f"UPDATE supervised_validation_attachments SET {column}=:value WHERE id=:id")
                with target.begin() as connection: connection.execute(statement, {"value": value, "id": attachment_ids[0]})
                try:
                    assert verify("attachment-state-" + column)["checks"]["validation_issuances"] == "failed"
                finally:
                    with target.begin() as connection: connection.execute(statement, {"value": original, "id": attachment_ids[0]})
                _assert_only_download_audits(before, _database_snapshot(target), document_ids)
            before = _database_snapshot(target)
            assert verify("evidence-corrected")["passed"]
            _assert_only_download_audits(before, _database_snapshot(target), document_ids, attachment_ids=attachment_ids)
            _assert_restored_api_writes(base, context, expected, tmp_path)
            changed = verify("business-changed-after-synthetic-write")
            assert not changed["passed"] and changed["checks"]["facility"] == "failed"
    finally: target.dispose()
    assert _database_snapshot(database.engine) == source_fixture[3]
    # Reusing a populated target is refused even with new object/archive paths.
    config["restore_objects_path"] = str(tmp_path / "retry-objects")
    config["archive_path"] = str(tmp_path / "retry-archive")
    repeated = backup.run_backup(config, env, rehearsal=True)
    assert not repeated["passed"] and repeated["checks"]["backup_created"] == "failed"
    assert not Path(config["archive_path"]).exists()
    assert _database_snapshot(database.engine) == source_fixture[3]


@pytest.mark.parametrize("table", ["documents", "credit_reports", "supervised_validation_attachments"])
def test_local_attachment_backup_refuses_s3_version_bindings(tmp_path, source_fixture, table):
    config, env = _configuration(tmp_path, source_fixture, os.environ["POSTGRES_BACKUP_FUNCTION_DATABASE_URL"])
    before = _database_snapshot(database.engine)
    with database.engine.begin() as connection:
        document_id = connection.scalar(text(f"SELECT id FROM {table} ORDER BY id LIMIT 1"))
        assert document_id
        connection.execute(text(f"UPDATE {table} SET object_version_id='synthetic-bound-version' WHERE id=:id"), {"id": document_id})
    try:
        bound = _database_snapshot(database.engine)
        result = backup.run_backup(config, env, rehearsal=True)
        _save(tmp_path, result)
        assert not result["passed"] and result["checks"]["backup_created"] == "failed"
        assert not Path(config["archive_path"]).exists()
        assert _database_snapshot(database.engine) == bound
    finally:
        with database.engine.begin() as connection:
            connection.execute(text(f"UPDATE {table} SET object_version_id=NULL WHERE id=:id"), {"id": document_id})
    assert _database_snapshot(database.engine) == before


@pytest.mark.parametrize("table,key_column", [("credit_reports", "object_key"), ("supervised_validation_attachments", "storage_key")])
def test_backup_refuses_missing_report_or_validation_file(tmp_path, source_fixture, table, key_column):
    config, env = _configuration(tmp_path, source_fixture, os.environ["POSTGRES_BACKUP_FUNCTION_DATABASE_URL"])
    with database.engine.connect() as connection:
        key = connection.scalar(text(f"SELECT {key_column} FROM {table} ORDER BY id LIMIT 1"))
    original = Path(config["source_objects_path"]) / key
    held = tmp_path / "held-synthetic-fixture"
    original.rename(held)
    try:
        result = backup.run_backup(config, env, rehearsal=True)
        _save(tmp_path, result)
        assert not result["passed"] and result["checks"]["backup_created"] == "failed"
        assert result["checks"]["restore_completed"] == "not_run"
        assert _database_snapshot(database.engine) == source_fixture[3]
    finally:
        held.rename(original)


def test_empty_target_guard_refuses_standalone_function(tmp_path, source_fixture):
    config, env = _configuration(tmp_path, source_fixture, os.environ["POSTGRES_BACKUP_FUNCTION_DATABASE_URL"])
    target = create_engine(env["RESTORE_PG_URL"])
    try:
        with target.begin() as connection:
            connection.execute(text("CREATE FUNCTION public.synthetic_existing_object() RETURNS integer LANGUAGE SQL AS 'SELECT 1'"))
        result = backup.run_backup(config, env, rehearsal=True)
        _save(tmp_path, result)
        assert not result["passed"] and result["checks"]["backup_created"] == "failed"
        assert not Path(config["archive_path"]).exists()
        with target.connect() as connection:
            assert connection.scalar(text("SELECT public.synthetic_existing_object()")) == 1
    finally: target.dispose()


def test_same_configured_database_is_refused_without_connection(tmp_path, source_fixture, monkeypatch):
    url = backup.make_url(os.environ["DATABASE_URL"])
    value = url.update_query_dict({"connect_timeout": "9"}).render_as_string(hide_password=False)
    config, env = _configuration(tmp_path, source_fixture, value)
    with monkeypatch.context() as isolated:
        isolated.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("same address reached connection setup"))
        with pytest.raises(backup.BackupDatabaseOverlap):
            backup.run_backup(config, env, rehearsal=True)
    assert not Path(config["archive_path"]).exists()
    assert not Path(config["restore_objects_path"]).exists()
    assert _database_snapshot(database.engine) == source_fixture[3]


def test_same_physical_database_via_endpoint_alias_is_refused(tmp_path, source_fixture, monkeypatch):
    url = backup.make_url(os.environ["DATABASE_URL"])
    # Distinct socket paths can resolve to the same PostgreSQL server.
    host, _ = backup.connection_endpoint(url)
    if not host.startswith("/"):
        pytest.skip("alias case requires an isolated Unix socket")
    value = url.update_query_dict({"host": host.rstrip("/") + "/."}).render_as_string(hide_password=False)
    assert backup.configured_database_address(url) != backup.configured_database_address(backup.make_url(value))
    config, env = _configuration(tmp_path, source_fixture, value)
    with monkeypatch.context() as isolated:
        isolated.setattr(backup, "create_engine", lambda *a, **k: pytest.fail("same approved identity reached connection setup"))
        with pytest.raises(backup.BackupDatabaseOverlap):
            backup.run_backup(config, env, rehearsal=True)
    # A distinct declared identity does not bypass the live identity check.
    config["restore_identity"]["cluster_id"] = "0"
    result = backup.run_backup(config, env, rehearsal=True)
    _save(tmp_path, result)
    assert not result["passed"] and result["checks"]["backup_created"] == "failed"
    assert not Path(config["archive_path"]).exists()
    assert not Path(config["restore_objects_path"]).exists()
    assert _database_snapshot(database.engine) == source_fixture[3]
