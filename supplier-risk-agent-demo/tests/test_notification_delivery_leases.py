from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
from threading import Event
from unittest.mock import patch

import pytest
from sqlalchemy import Select, select, update

import backend.database as database
from backend.db_models import AuditEventRecord, NotificationRecord, TenantNotificationChannelRecord, TenantNotificationDeliveryRecord
from backend.notification_delivery_repository import NotificationDeliveryError, NotificationDeliveryRepository
from backend.jobs.notification_delivery_dispatch import run_notification_delivery_dispatch
from backend.webhook_transport import WebhookResponse, WebhookSecurityError
from tests.database_support import IsolatedTestDatabase
from tests import test_notification_delivery as notification_fixtures


TENANT_ID = notification_fixtures.TENANT_ID


@pytest.fixture(scope="module", autouse=True)
def isolated_database():
    db = IsolatedTestDatabase()
    db.start()
    yield db
    db.stop()


@pytest.fixture(autouse=True)
def clean_deliveries(isolated_database):
    with database.SessionLocal() as session:
        session.query(AuditEventRecord).filter(AuditEventRecord.aggregate_type.in_([
            "tenant_notification_channel", "tenant_notification_delivery", "notification_delivery_dispatch",
        ])).delete(synchronize_session=False)
        session.query(TenantNotificationDeliveryRecord).delete()
        session.query(TenantNotificationChannelRecord).delete()
        session.query(NotificationRecord).filter(NotificationRecord.tenant_id == TENANT_ID).delete()
        session.commit()
    with patch.dict(os.environ, {"TENANT_NOTIFICATION_WEBHOOK_SECRET": "lease-test-secret"}):
        yield


def pending_delivery(max_attempts=3):
    notification_id = notification_fixtures.TestTenantNotificationDelivery._notification()
    config = notification_fixtures.TestTenantNotificationDelivery._channel(
        delivery_mode="live", endpoint_url="https://hooks.example.com/model-risk", max_attempts=max_attempts,
    )
    with database.SessionLocal() as session:
        repo = NotificationDeliveryRepository(session)
        channel_view = repo.create_channel(TENANT_ID, config, "maker", "Maker")
        channel = session.get(TenantNotificationChannelRecord, channel_view["id"])
        # API preflight has its own regression; these tests isolate worker ownership.
        channel.status = "active"
        notification = session.get(NotificationRecord, notification_id)
        record = repo._create_delivery(channel, notification, "maker", datetime.now(timezone.utc))
        session.commit()
        return record.id, channel.id, config


def accepted(*args, **kwargs):
    return WebhookResponse(200, {"x-hengxin-event-id": kwargs["headers"]["X-Hengxin-Webhook-Id"]}, b"OK", "8.8.8.8")


def attempt(delivery_id, actor="worker"):
    with database.SessionLocal() as session:
        repo = NotificationDeliveryRepository(session)
        return repo._attempt_delivery(repo._delivery(TENANT_ID, delivery_id), actor, datetime.now(timezone.utc), manual=False)


def test_claim_committed_before_send_and_competing_worker_cannot_send():
    delivery_id, _, _ = pending_delivery()
    sending, release = Event(), Event()

    def blocked_send(*args, **kwargs):
        with database.SessionLocal() as observer:
            record = observer.get(TenantNotificationDeliveryRecord, delivery_id)
            assert record.lease_token
            assert record.attempt_count == 1
            assert record.delivery_history_json[-1]["outcome"] == "in_flight"
            # A second writer must not be blocked by the sending worker's transaction.
            observer.execute(update(NotificationRecord).where(NotificationRecord.id == record.notification_id).values(status="read"))
            observer.commit()
        assert kwargs["before_send"]()
        sending.set()
        assert release.wait(10)
        return accepted(*args, **kwargs)

    with patch("backend.notification_delivery_repository.post_webhook", side_effect=blocked_send) as transport:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(attempt, delivery_id, "worker-a")
            try:
                assert sending.wait(10)
                second = pool.submit(attempt, delivery_id, "worker-b")
                assert second.result(timeout=10) is None
            finally:
                release.set()
            assert first.result(timeout=10).status == "delivered"
        assert transport.call_count == 1
    with database.SessionLocal() as session:
        record = session.get(TenantNotificationDeliveryRecord, delivery_id)
        assert record.attempt_count == 1
        assert record.lease_token is None


def test_expired_claim_is_recovered_and_stale_result_cannot_overwrite():
    delivery_id, _, _ = pending_delivery()
    nested = False

    def recover_then_fail(*args, **kwargs):
        nonlocal nested
        if nested:
            return accepted(*args, **kwargs)
        nested = True
        with database.SessionLocal() as session:
            session.execute(update(TenantNotificationDeliveryRecord).where(
                TenantNotificationDeliveryRecord.id == delivery_id,
            ).values(lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
            session.commit()
        assert not kwargs["before_send"]()
        assert attempt(delivery_id, "recovery-worker").status == "delivered"
        return WebhookResponse(503, {}, b"failure", "8.8.8.8")

    with patch("backend.notification_delivery_repository.post_webhook", side_effect=recover_then_fail):
        assert attempt(delivery_id, "stale-worker") is None
    with database.SessionLocal() as session:
        record = session.get(TenantNotificationDeliveryRecord, delivery_id)
        assert record.status == "delivered"
        assert record.attempt_count == 2
        assert record.delivery_history_json[0]["outcome"] == "unknown"
        assert record.delivery_history_json[1]["outcome"] == "delivered"
        assert record.lease_token is None


def test_disable_during_send_revokes_lease_and_old_result_cannot_overwrite():
    delivery_id, channel_id, config = pending_delivery()

    def disable_then_accept(*args, **kwargs):
        with database.SessionLocal() as session:
            channel = session.get(TenantNotificationChannelRecord, channel_id)
            NotificationDeliveryRepository(session).update_channel(
                TENANT_ID, channel_id, channel.row_version, {**config, "status": "disabled"}, "admin",
            )
        assert not kwargs["before_send"]()
        return accepted(*args, **kwargs)

    with patch("backend.notification_delivery_repository.post_webhook", side_effect=disable_then_accept):
        assert attempt(delivery_id) is None
    with database.SessionLocal() as session:
        record = session.get(TenantNotificationDeliveryRecord, delivery_id)
        assert record.status == "cancelled"
        assert record.lease_token is None
        assert record.delivered_at is None
        assert record.delivery_history_json[-1]["outcome"] == "unknown"


def test_scan_cancels_business_delivery_enqueued_after_channel_was_disabled():
    delivery_id, channel_id, _ = pending_delivery()
    with database.SessionLocal() as session:
        channel = session.get(TenantNotificationChannelRecord, channel_id)
        channel.status = "disabled"
        session.commit()
        with patch("backend.notification_delivery_repository.post_webhook") as transport:
            result = run_notification_delivery_dispatch(session, tenant_id=TENANT_ID)
        transport.assert_not_called()
        assert result["tenant_count"] == 1
        assert result["runs"][0]["attempted"] == 0
        session.expire_all()
        assert session.get(TenantNotificationDeliveryRecord, delivery_id).status == "cancelled"


def test_crashed_last_attempt_requires_reconciliation_instead_of_unbounded_resend():
    delivery_id, _, _ = pending_delivery(max_attempts=1)
    with database.SessionLocal() as session:
        repo = NotificationDeliveryRepository(session)
        claimed = repo._claim_delivery(repo._delivery(TENANT_ID, delivery_id), "crashed", datetime.now(timezone.utc), False)
        assert claimed.attempt_count == 1
        session.execute(update(TenantNotificationDeliveryRecord).where(
            TenantNotificationDeliveryRecord.id == delivery_id,
        ).values(lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        session.commit()
    with patch("backend.notification_delivery_repository.post_webhook") as transport:
        result = attempt(delivery_id)
    transport.assert_not_called()
    assert result.status == "dead_letter"
    assert result.attempt_count == 1
    assert result.delivery_history_json[0]["outcome"] == "unknown"
    assert result.lease_token is None


def test_manual_retry_competes_with_claim_and_checks_tenant_and_version():
    delivery_id, _, _ = pending_delivery()
    with patch("backend.notification_delivery_repository.post_webhook", return_value=WebhookResponse(503, {}, b"", "8.8.8.8")):
        result = attempt(delivery_id)
    version = result.row_version
    with database.SessionLocal() as session:
        repo = NotificationDeliveryRepository(session)
        record = repo._delivery(TENANT_ID, delivery_id)
        repo._claim_delivery(record, "scanner", datetime.now(timezone.utc) + timedelta(seconds=60), False)
    with database.SessionLocal() as session:
        repo = NotificationDeliveryRepository(session)
        with pytest.raises(NotificationDeliveryError) as wrong_tenant:
            repo.retry_delivery("tenant-demo-alternate", delivery_id, version, "admin")
        assert wrong_tenant.value.status_code == 404
        with pytest.raises(NotificationDeliveryError) as conflict:
            repo.retry_delivery(TENANT_ID, delivery_id, version, "admin")
        assert conflict.value.status_code == 409


def test_retry_signs_exact_wire_bytes_with_fresh_timestamp_and_stable_identity():
    delivery_id, _, _ = pending_delivery()
    with database.SessionLocal() as session:
        record = session.get(TenantNotificationDeliveryRecord, delivery_id)
        record.signature_timestamp = "1"
        session.commit()
    requests = []

    def signed_response(*args, **kwargs):
        requests.append(kwargs)
        headers, body = kwargs["headers"], kwargs["body"]
        expected = hmac.new(b"lease-test-secret", headers["X-Hengxin-Timestamp"].encode() + b"." + body, hashlib.sha256).hexdigest()
        assert headers["X-Hengxin-Signature"] == f"sha256={expected}"
        assert headers["X-Hengxin-Timestamp"] != "1"
        return WebhookResponse(503, {}, b"", "8.8.8.8") if len(requests) == 1 else accepted(*args, **kwargs)

    with patch("backend.notification_delivery_repository.post_webhook", side_effect=signed_response):
        first = attempt(delivery_id)
        class LaterDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(seconds=2)
        with database.SessionLocal() as session, patch("backend.notification_delivery_repository.datetime", LaterDatetime):
            result = NotificationDeliveryRepository(session).retry_delivery(TENANT_ID, delivery_id, first.row_version, "admin")
    assert result["status"] == "delivered"
    assert len(requests) == 2
    assert requests[0]["body"] == requests[1]["body"]
    assert requests[0]["headers"]["X-Hengxin-Timestamp"] != requests[1]["headers"]["X-Hengxin-Timestamp"]
    assert requests[0]["headers"]["Idempotency-Key"] == requests[1]["headers"]["Idempotency-Key"]
    assert all("signature_timestamp" in entry and "signature" in entry for entry in result["history"])


@pytest.mark.parametrize("mutation", ["payload", "endpoint", "config"])
def test_tampered_frozen_delivery_never_sends(mutation):
    delivery_id, _, _ = pending_delivery()
    with database.SessionLocal() as session:
        record = session.get(TenantNotificationDeliveryRecord, delivery_id)
        if mutation == "payload":
            record.payload_json = {"tampered": True}
        elif mutation == "endpoint":
            record.endpoint_url = "https://127.0.0.1/metadata"
        else:
            record.transport_config_json = {**record.transport_config_json, "timeout_seconds": 3600}
        session.commit()
    with patch("backend.notification_delivery_repository.post_webhook") as transport:
        result = attempt(delivery_id)
    transport.assert_not_called()
    assert result.status == "dead_letter"
    assert "DELIVERY_SNAPSHOT_MISMATCH" in result.last_error


def test_security_failure_is_terminal_and_network_errors_are_redacted():
    delivery_id, _, _ = pending_delivery()
    with patch("backend.notification_delivery_repository.post_webhook", side_effect=RuntimeError("https://user:secret@host/path?api_key=private")):
        result = attempt(delivery_id)
    assert result.status == "retry_scheduled"
    assert result.last_error == "投递失败：RuntimeError"
    with database.SessionLocal() as session, patch("backend.notification_delivery_repository.post_webhook", side_effect=WebhookSecurityError("ENDPOINT_ADDRESS_BLOCKED")):
        result = NotificationDeliveryRepository(session).retry_delivery(TENANT_ID, delivery_id, result.row_version, "admin")
    assert result["status"] == "dead_letter"
    assert "ENDPOINT_ADDRESS_BLOCKED" in result["last_error"]
    assert "secret@" not in str(result["history"])


@pytest.mark.parametrize("endpoint", ["https://[broken", "https://hooks.example.com:0", "https://user:secret@hooks.example.com"])
def test_invalid_live_channel_configuration_returns_domain_error(endpoint):
    config = notification_fixtures.TestTenantNotificationDelivery._channel(delivery_mode="live", endpoint_url=endpoint)
    with database.SessionLocal() as session, pytest.raises(NotificationDeliveryError) as error:
        NotificationDeliveryRepository(session).create_channel(TENANT_ID, config, "admin", "Admin")
    assert error.value.status_code == 422


def test_enqueue_unique_conflict_uses_savepoint_and_remains_idempotent():
    delivery_id, _, _ = pending_delivery()
    with database.SessionLocal() as session:
        repo = NotificationDeliveryRepository(session)
        execute = session.execute
        calls = 0

        def stale_pair_lookup(statement, *args, **kwargs):
            nonlocal calls
            if isinstance(statement, Select):
                if list(statement.selected_columns.keys()) == ["channel_id", "notification_id"]:
                    calls += 1
                    class Empty:
                        def all(self):
                            return []
                    return Empty()
            return execute(statement, *args, **kwargs)

        with patch.object(session, "execute", side_effect=stale_pair_lookup), patch("backend.notification_delivery_repository.post_webhook", side_effect=accepted):
            summary = repo.scan_and_dispatch(TENANT_ID, "scanner")
        assert calls == 1
        assert summary["deliveries_created"] == 0
        assert summary["delivered"] == 1
        assert session.scalar(select(TenantNotificationDeliveryRecord.id)) == delivery_id
