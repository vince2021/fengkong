"""Tenant-scoped notification channels and auditable outbound delivery."""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from uuid import uuid4

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from backend.db_models import AuditEventRecord, NotificationRecord, TenantNotificationChannelRecord, TenantNotificationDeliveryRecord
from backend.repository import AuditRepository, content_hash
from backend.secret_provider import SecretProvider, SecretProviderError, build_secret_provider
from backend.webhook_transport import WebhookSecurityError, post_webhook, validate_endpoint


SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
SECRET_REFERENCE_PATTERN = re.compile(r"^env:[A-Z][A-Z0-9_]{2,127}$")
CHANNEL_TEST_EVENT = "tenant.notification.channel_test"
DEAD_LETTER_SLA_MINUTES = 30
DELIVERY_LEASE_SECONDS = 120
SENDABLE_STATUSES = ("pending", "retry_scheduled")


class NotificationDeliveryError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class NotificationDeliveryRepository:
    def __init__(self, session: Session, secret_provider: SecretProvider | None = None) -> None:
        self.session = session
        self.audit = AuditRepository(session)
        self.secret_provider = secret_provider or build_secret_provider()

    def list_channels(self, tenant_id: str) -> list[dict]:
        rows = self.session.scalars(select(TenantNotificationChannelRecord).where(
            TenantNotificationChannelRecord.tenant_id == tenant_id,
        ).order_by(TenantNotificationChannelRecord.status, TenantNotificationChannelRecord.created_at.desc())).all()
        return [self._channel_view(row) for row in rows]

    def create_channel(self, tenant_id: str, payload: dict, actor_subject: str, actor_name: str) -> dict:
        config = self._validate_channel(payload)
        if config["delivery_mode"] == "live":
            config["status"] = "disabled"
        record = TenantNotificationChannelRecord(
            id=str(uuid4()), tenant_id=tenant_id, created_by=actor_subject, created_by_name=actor_name,
            **config,
        )
        record.secret_generation = 1
        self.session.add(record)
        try:
            self.session.flush()
            self.audit.append("tenant_notification_channel", record.id, "tenant_notification_channel_created", actor_subject, {
                "tenant_id": tenant_id, "name": record.name, "delivery_mode": record.delivery_mode,
                "endpoint_url": record.endpoint_url, "secret_reference": record.secret_reference,
                "categories": record.subscribed_categories_json, "roles": record.recipient_roles_json,
            })
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise NotificationDeliveryError("CHANNEL_NAME_CONFLICT", "当前租户已存在同名通知渠道", 409) from exc
        self.session.refresh(record)
        return self._channel_view(record)

    def rotate_channel_secret(self, tenant_id: str, channel_id: str, expected_row_version: int,
                              secret_reference: str, reason: str, actor_subject: str) -> dict:
        record = self._channel(tenant_id, channel_id)
        if record.row_version != expected_row_version:
            raise NotificationDeliveryError("ROW_VERSION_CONFLICT", "通知渠道已被更新，请刷新后重试", 409)
        secret_reference = secret_reference.strip()
        if not SECRET_REFERENCE_PATTERN.fullmatch(secret_reference):
            raise NotificationDeliveryError("SECRET_REFERENCE_INVALID", "密钥必须使用 env:VARIABLE_NAME 引用，不能保存明文")
        if record.delivery_mode == "live" and not self.secret_provider.is_configured(secret_reference, mode=record.delivery_mode):
            raise NotificationDeliveryError("SECRET_NOT_CONFIGURED", "正式渠道引用的环境密钥尚未配置", 409)
        old_reference = record.secret_reference
        record.secret_reference = secret_reference
        record.secret_generation += 1
        record.status = "disabled"
        try:
            self.session.flush()
            self._cancel_disabled_deliveries(tenant_id, actor_subject, channel_id=channel_id)
            self.audit.append("tenant_notification_channel", channel_id, "tenant_notification_channel_secret_rotated", actor_subject, {
                "tenant_id": tenant_id, "reason": reason.strip(),
                "old_secret_reference": old_reference, "new_secret_reference": secret_reference,
                "secret_generation": record.secret_generation, "preflight_invalidated": True,
            })
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise NotificationDeliveryError("CONCURRENT_UPDATE", "通知渠道密钥轮换发生并发冲突", 409) from exc
        self.session.refresh(record)
        return self._channel_view(record)

    def update_channel(self, tenant_id: str, channel_id: str, expected_row_version: int, payload: dict, actor_subject: str) -> dict:
        record = self._channel(tenant_id, channel_id)
        if record.row_version != expected_row_version:
            raise NotificationDeliveryError("ROW_VERSION_CONFLICT", "通知渠道已被更新，请刷新后重试", 409)
        config = self._validate_channel(payload)
        proposed_hash = content_hash(self._channel_snapshot_from_config(channel_id, config, record.secret_generation))
        if config["delivery_mode"] == "live" and config["status"] == "active" and not self._has_successful_preflight(
            tenant_id, channel_id, proposed_hash,
        ):
            raise NotificationDeliveryError(
                "LIVE_PREFLIGHT_REQUIRED", "正式渠道的当前配置尚未通过测试投递，不能启用", 409,
            )
        prior_status = record.status
        for key, value in config.items():
            setattr(record, key, value)
        try:
            self.session.flush()
            if prior_status != "disabled" and record.status == "disabled":
                self._cancel_disabled_deliveries(tenant_id, actor_subject, channel_id=record.id)
            self.audit.append("tenant_notification_channel", record.id, "tenant_notification_channel_updated", actor_subject, {
                "tenant_id": tenant_id, "status": record.status, "delivery_mode": record.delivery_mode,
                "endpoint_url": record.endpoint_url, "categories": record.subscribed_categories_json,
                "roles": record.recipient_roles_json,
            })
            self.session.commit()
        except (IntegrityError, StaleDataError) as exc:
            self.session.rollback()
            raise NotificationDeliveryError("CONCURRENT_UPDATE", "通知渠道更新发生并发冲突", 409) from exc
        self.session.refresh(record)
        return self._channel_view(record)

    def test_channel(self, tenant_id: str, channel_id: str, expected_row_version: int, actor_subject: str) -> dict:
        channel = self._channel(tenant_id, channel_id)
        if channel.row_version != expected_row_version:
            raise NotificationDeliveryError("ROW_VERSION_CONFLICT", "通知渠道已被更新，请刷新后重试", 409)
        now = self._as_utc(datetime.now(timezone.utc))
        notification = NotificationRecord(
            id=str(uuid4()), tenant_id=tenant_id, case_id=None, counterparty_id=None,
            recipient_role="integration_admin", recipient_subject=actor_subject,
            category="notification_channel_test", level="preflight", severity="info",
            title=f"通知渠道测试：{channel.name}", message="验证端点连通性、签名、幂等键和业务回执。",
            action_json={"page": "operations", "target": "notification-delivery-operations"},
            dedup_key=f"notification-channel-test:{channel.id}:{uuid4()}", status="resolved",
        )
        self.session.add(notification)
        self.session.flush()
        delivery = self._create_delivery(channel, notification, actor_subject, now, event_type=CHANNEL_TEST_EVENT)
        channel_id, delivery_id = channel.id, delivery.id
        self.session.commit()
        self._attempt_delivery(delivery, actor_subject, now, manual=True)
        delivery = self._delivery(tenant_id, delivery_id)
        self.audit.append("tenant_notification_channel", channel.id, "tenant_notification_channel_tested", actor_subject, {
            "tenant_id": tenant_id, "delivery_id": delivery.id, "status": delivery.status,
            "channel_config_hash": delivery.channel_config_hash, "receipt_verified": bool(delivery.receipt_json.get("verified")),
        })
        self.session.commit()
        self.session.refresh(delivery)
        return {
            "channel_id": channel_id, "passed": delivery.status == "delivered",
            "channel_config_hash": delivery.channel_config_hash, "delivery": self._delivery_view(delivery),
        }

    def list_deliveries(self, tenant_id: str, status: str | None = None, limit: int = 100) -> dict:
        statement = select(TenantNotificationDeliveryRecord).where(
            TenantNotificationDeliveryRecord.tenant_id == tenant_id,
        )
        if status:
            statement = statement.where(TenantNotificationDeliveryRecord.status == status)
        rows = self.session.scalars(statement.order_by(
            TenantNotificationDeliveryRecord.created_at.desc(), TenantNotificationDeliveryRecord.id.desc(),
        ).limit(limit)).all()
        counts = dict(self.session.execute(select(
            TenantNotificationDeliveryRecord.status, func.count(TenantNotificationDeliveryRecord.id),
        ).where(
            TenantNotificationDeliveryRecord.tenant_id == tenant_id,
        ).group_by(TenantNotificationDeliveryRecord.status)).all())
        return {
            "counts": {key: int(counts.get(key, 0)) for key in ("pending", "retry_scheduled", "delivered", "dead_letter", "cancelled")},
            "items": [self._delivery_view(row) for row in rows],
        }

    def delivery_operations(self, tenant_id: str, window_hours: int = 24, now: datetime | None = None) -> dict:
        observed_at = self._as_utc(now or datetime.now(timezone.utc))
        window_start = observed_at - timedelta(hours=window_hours)
        channels = self.session.scalars(select(TenantNotificationChannelRecord).where(
            TenantNotificationChannelRecord.tenant_id == tenant_id,
        ).order_by(TenantNotificationChannelRecord.created_at, TenantNotificationChannelRecord.id)).all()
        deliveries = self.session.scalars(select(TenantNotificationDeliveryRecord).where(
            TenantNotificationDeliveryRecord.tenant_id == tenant_id,
            TenantNotificationDeliveryRecord.created_at >= window_start,
        ).order_by(TenantNotificationDeliveryRecord.created_at.desc())).all()
        business = [row for row in deliveries if row.event_type != CHANNEL_TEST_EVENT]
        attempted = [row for row in business if row.attempt_count > 0]
        delivered = [row for row in business if row.status == "delivered"]
        dead_letters = [row for row in business if row.status == "dead_letter"]
        open_rows = [row for row in business if row.status in {"pending", "retry_scheduled"}]
        retry_due = [row for row in business if row.status == "retry_scheduled" and row.next_attempt_at and self._as_utc(row.next_attempt_at) <= observed_at]
        dead_letter_breaches = [row for row in dead_letters if self._age_seconds(row.updated_at or row.created_at, observed_at) >= DEAD_LETTER_SLA_MINUTES * 60]
        terminal_count = len(delivered) + len(dead_letters)
        delivery_rate = round(len(delivered) / terminal_count, 4) if terminal_count else None
        latencies = sorted(
            self._age_seconds(row.created_at, self._as_utc(row.delivered_at)) * 1000
            for row in delivered if row.created_at and row.delivered_at
        )
        p95_latency_ms = round(latencies[max(0, math.ceil(len(latencies) * 0.95) - 1)], 2) if latencies else None
        oldest_open_seconds = max((self._age_seconds(row.created_at, observed_at) for row in open_rows), default=0)
        latest_dispatch = self.session.scalar(select(AuditEventRecord).where(
            AuditEventRecord.tenant_id == tenant_id,
            AuditEventRecord.aggregate_type == "notification_delivery_dispatch",
        ).order_by(AuditEventRecord.created_at.desc(), AuditEventRecord.id.desc()).limit(1))
        recent_failures = [row for row in attempted if row.last_error][:10]
        per_channel = []
        for channel in channels:
            channel_rows = [row for row in business if row.channel_id == channel.id]
            channel_delivered = sum(row.status == "delivered" for row in channel_rows)
            channel_dead = sum(row.status == "dead_letter" for row in channel_rows)
            channel_terminal = channel_delivered + channel_dead
            latest_failure = next((row for row in channel_rows if row.last_error), None)
            latest_success = next((row for row in channel_rows if row.status == "delivered"), None)
            preflight = self._preflight_view(channel)
            per_channel.append({
                "channel_id": channel.id, "name": channel.name, "status": channel.status,
                "delivery_mode": channel.delivery_mode, "preflight_status": preflight["status"],
                "attempted": sum(row.attempt_count > 0 for row in channel_rows),
                "delivered": channel_delivered, "dead_letter": channel_dead,
                "retry_scheduled": sum(row.status == "retry_scheduled" for row in channel_rows),
                "delivery_rate": round(channel_delivered / channel_terminal, 4) if channel_terminal else None,
                "latest_success_at": latest_success.delivered_at.isoformat() if latest_success and latest_success.delivered_at else None,
                "latest_error": latest_failure.last_error if latest_failure else None,
            })
        active_channels = sum(row.status == "active" for row in channels)
        if not channels:
            health = "not_configured"
        elif dead_letter_breaches:
            health = "incident"
        elif not active_channels or dead_letters or retry_due:
            health = "degraded"
        else:
            health = "healthy"
        return {
            "schema_version": "notification-delivery-operations-v1", "tenant_id": tenant_id,
            "observed_at": observed_at.isoformat(), "window_hours": window_hours, "health": health,
            "sla": {"dead_letter_minutes": DEAD_LETTER_SLA_MINUTES},
            "channels": {"total": len(channels), "active": active_channels, "items": per_channel},
            "deliveries": {
                "created": len(business), "attempted": len(attempted), "delivered": len(delivered),
                "pending": sum(row.status == "pending" for row in business),
                "retry_scheduled": sum(row.status == "retry_scheduled" for row in business),
                "retry_due": len(retry_due), "dead_letter": len(dead_letters),
                "dead_letter_sla_breaches": len(dead_letter_breaches),
                "cancelled": sum(row.status == "cancelled" for row in business),
                "delivery_rate": delivery_rate, "p95_end_to_end_latency_ms": p95_latency_ms,
                "oldest_open_seconds": oldest_open_seconds,
            },
            "last_dispatch_at": latest_dispatch.created_at.isoformat() if latest_dispatch else None,
            "recent_failures": [{
                "delivery_id": row.id, "channel_id": row.channel_id, "status": row.status,
                "status_code": row.last_status_code, "error": row.last_error,
                "attempt_count": row.attempt_count, "occurred_at": (row.updated_at or row.created_at).isoformat(),
            } for row in recent_failures],
        }

    def scan_and_dispatch(self, tenant_id: str, actor_subject: str, limit: int = 100, now: datetime | None = None) -> dict:
        scan_at = self._as_utc(now or datetime.now(timezone.utc))
        channels = self.session.scalars(select(TenantNotificationChannelRecord).where(
            TenantNotificationChannelRecord.tenant_id == tenant_id,
            TenantNotificationChannelRecord.status == "active",
        ).order_by(TenantNotificationChannelRecord.created_at, TenantNotificationChannelRecord.id)).all()
        notifications = self.session.scalars(select(NotificationRecord).where(
            NotificationRecord.tenant_id == tenant_id,
            NotificationRecord.status != "resolved",
        ).order_by(NotificationRecord.created_at, NotificationRecord.id).limit(limit)).all()
        channel_ids = [row.id for row in channels]
        notification_ids = [row.id for row in notifications]
        existing_pairs = set()
        if channel_ids and notification_ids:
            existing_pairs = set(self.session.execute(select(
                TenantNotificationDeliveryRecord.channel_id,
                TenantNotificationDeliveryRecord.notification_id,
            ).where(
                TenantNotificationDeliveryRecord.tenant_id == tenant_id,
                TenantNotificationDeliveryRecord.channel_id.in_(channel_ids),
                TenantNotificationDeliveryRecord.notification_id.in_(notification_ids),
            )).all())
        created = 0
        for notification in notifications:
            for channel in channels:
                if (channel.id, notification.id) in existing_pairs or not self._matches(channel, notification):
                    continue
                try:
                    with self.session.begin_nested():
                        self._create_delivery(channel, notification, actor_subject, scan_at)
                    created += 1
                except IntegrityError:
                    existing = self.session.scalar(select(TenantNotificationDeliveryRecord.id).where(
                        TenantNotificationDeliveryRecord.tenant_id == tenant_id,
                        TenantNotificationDeliveryRecord.idempotency_key == f"notification:{notification.id}:channel:{channel.id}",
                    ))
                    if existing is None:
                        raise
        channel_count, notification_count = len(channels), len(notifications)
        self.session.commit()
        self._cancel_disabled_deliveries(tenant_id, actor_subject)
        self.session.commit()
        due = self.session.scalars(select(TenantNotificationDeliveryRecord).where(
            TenantNotificationDeliveryRecord.tenant_id == tenant_id,
            TenantNotificationDeliveryRecord.status.in_(["pending", "retry_scheduled"]),
            or_(
                TenantNotificationDeliveryRecord.next_attempt_at.is_(None),
                TenantNotificationDeliveryRecord.next_attempt_at <= scan_at,
            ),
            or_(TenantNotificationDeliveryRecord.lease_token.is_(None),
                TenantNotificationDeliveryRecord.lease_expires_at <= datetime.now(timezone.utc)),
        ).order_by(TenantNotificationDeliveryRecord.created_at, TenantNotificationDeliveryRecord.id).limit(limit)).all()
        attempted = delivered = retry_scheduled = dead_letter = 0
        for delivery in due:
            result = self._attempt_delivery(delivery, actor_subject, scan_at, manual=False)
            if result is None:
                continue
            attempted += 1
            delivered += int(result.status == "delivered")
            retry_scheduled += int(result.status == "retry_scheduled")
            dead_letter += int(result.status == "dead_letter")
        self.audit.append("notification_delivery_dispatch", f"{tenant_id}:{scan_at.isoformat()}", "tenant_notification_delivery_dispatched", actor_subject, {
            "tenant_id": tenant_id, "channels": channel_count, "notifications_scanned": notification_count,
            "deliveries_created": created, "attempted": attempted, "delivered": delivered,
            "retry_scheduled": retry_scheduled, "dead_letter": dead_letter,
        })
        self.session.commit()
        return {
            "scanned_at": scan_at.isoformat(), "channels": channel_count, "notifications_scanned": notification_count,
            "deliveries_created": created, "attempted": attempted, "delivered": delivered,
            "retry_scheduled": retry_scheduled, "dead_letter": dead_letter,
        }

    def retry_delivery(self, tenant_id: str, delivery_id: str, expected_row_version: int, actor_subject: str, redeliver: bool = False) -> dict:
        record = self._delivery(tenant_id, delivery_id)
        if record.row_version != expected_row_version:
            raise NotificationDeliveryError("ROW_VERSION_CONFLICT", "投递记录已变化，请刷新后重试", 409)
        if redeliver:
            if record.status != "dead_letter":
                raise NotificationDeliveryError("REDELIVERY_NOT_ALLOWED", "只有死信记录可以人工重放", 409)
        elif record.status != "retry_scheduled":
            raise NotificationDeliveryError("RETRY_NOT_ALLOWED", "只有等待重试的记录可以立即重试", 409)
        result = self._attempt_delivery(record, actor_subject, datetime.now(timezone.utc), manual=True, redeliver=redeliver)
        if result is None:
            raise NotificationDeliveryError("DELIVERY_LEASE_CONFLICT", "投递已被其他工作进程领取或更新，请刷新后重试", 409)
        return self._delivery_view(result)

    def _create_delivery(self, channel: TenantNotificationChannelRecord, notification: NotificationRecord, actor_subject: str, now: datetime, event_type: str = "tenant.notification.created") -> TenantNotificationDeliveryRecord:
        channel_snapshot = self._channel_snapshot(channel)
        payload = {
            "schema_version": "tenant-notification-event-v1",
            "event": event_type,
            "tenant_id": notification.tenant_id,
            "notification": {
                "id": notification.id, "category": notification.category, "level": notification.level,
                "severity": notification.severity, "title": notification.title, "message": notification.message,
                "recipient_role": notification.recipient_role, "recipient_subject": notification.recipient_subject,
                "action": deepcopy(notification.action_json or {}),
                "created_at": notification.created_at.isoformat() if notification.created_at else now.isoformat(),
            },
        }
        delivery_id = str(uuid4())
        timestamp = str(int(now.timestamp()))
        signature = self._sign(timestamp, payload, self._resolve_secret(channel.secret_reference, channel.delivery_mode))
        record = TenantNotificationDeliveryRecord(
            id=delivery_id, tenant_id=notification.tenant_id, channel_id=channel.id, notification_id=notification.id,
            idempotency_key=f"notification:{notification.id}:channel:{channel.id}",
            event_type=event_type, endpoint_url=channel.endpoint_url,
            delivery_mode=channel.delivery_mode, secret_reference=channel.secret_reference,
            secret_generation=channel.secret_generation,
            require_receipt=channel.require_receipt, transport_config_json=channel_snapshot,
            channel_config_hash=content_hash(channel_snapshot), payload_json=payload, payload_hash=content_hash(payload),
            signature_timestamp=timestamp, signature=signature, attempt_count=0, max_attempts=channel.max_attempts,
            status="pending", delivery_history_json=[], receipt_json={}, manual_redelivery_count=0,
        )
        self.session.add(record)
        self.session.flush()
        self.audit.append("tenant_notification_delivery", record.id, "tenant_notification_delivery_created", actor_subject, {
            "tenant_id": record.tenant_id, "notification_id": record.notification_id, "channel_id": record.channel_id,
            "payload_hash": record.payload_hash, "channel_config_hash": record.channel_config_hash,
        })
        return record

    def _cancel_disabled_deliveries(self, tenant_id: str, actor_subject: str, channel_id: str | None = None) -> None:
        model = TenantNotificationDeliveryRecord
        conditions = [
            model.tenant_id == tenant_id, model.status.in_(SENDABLE_STATUSES),
            select(TenantNotificationChannelRecord.id).where(
                TenantNotificationChannelRecord.tenant_id == tenant_id,
                TenantNotificationChannelRecord.id == model.channel_id,
                TenantNotificationChannelRecord.status == "disabled",
            ).exists(),
        ]
        if channel_id:
            conditions.append(model.channel_id == channel_id)
        else:
            conditions.append(model.event_type != CHANNEL_TEST_EVENT)
        cancelled = self.session.execute(update(model).where(*conditions).values(
            status="cancelled", next_attempt_at=None, last_error="通知渠道已停用，未完成投递已取消",
            lease_token=None, lease_owner=None, lease_acquired_at=None, lease_expires_at=None,
            row_version=model.row_version + 1,
        ).returning(model.id, model.delivery_history_json).execution_options(synchronize_session=False)).all()
        for delivery_id, prior_history in cancelled:
            history = deepcopy(prior_history or [])
            for entry in history:
                if entry.get("outcome") == "in_flight":
                    entry.update(outcome="unknown", error="渠道已停用，已发出的请求不能撤回，接收方处理结果未知")
            self.session.execute(update(model).where(model.tenant_id == tenant_id, model.id == delivery_id)
                                 .values(delivery_history_json=history).execution_options(synchronize_session=False))
            self.audit.append("tenant_notification_delivery", delivery_id, "tenant_notification_delivery_cancelled", actor_subject, {
                "tenant_id": tenant_id, "reason": "channel_disabled",
            })

    def _claim_delivery(self, record: TenantNotificationDeliveryRecord, actor_subject: str,
                        now: datetime, manual: bool, redeliver: bool = False) -> TenantNotificationDeliveryRecord | None:
        model = TenantNotificationDeliveryRecord
        acquired_at = datetime.now(timezone.utc)
        token = str(uuid4())
        tenant_id, delivery_id, version = record.tenant_id, record.id, record.row_version
        history = deepcopy(record.delivery_history_json or [])
        for attempt in history:
            if attempt.get("outcome") == "in_flight":
                attempt["outcome"] = "unknown"
                attempt["error"] = "投递租约已过期，接收方是否处理未知；重试需按幂等键去重"
        exhausted = not redeliver and record.attempt_count >= record.max_attempts
        attempt_count = 1 if redeliver else record.attempt_count + (0 if exhausted else 1)
        timestamp = str(int(acquired_at.timestamp()))
        try:
            secret = self.secret_provider.resolve(record.secret_reference, mode=record.delivery_mode)
        except SecretProviderError:
            secret = None
        signature = self._sign(timestamp, record.payload_json, secret) if secret else record.signature
        if not exhausted:
            history.append({
                "attempt": attempt_count, "attempted_at": now.isoformat(), "outcome": "in_flight",
                "manual": manual, "signature_timestamp": timestamp, "signature": signature,
                "lease_token": token,
            })
        values = {
            "status": "dead_letter" if exhausted else "pending", "next_attempt_at": None,
            "attempt_count": attempt_count, "delivery_history_json": history,
            "manual_redelivery_count": record.manual_redelivery_count + int(redeliver),
            "lease_token": None if exhausted else token,
            "lease_owner": None if exhausted else actor_subject[:128],
            "lease_acquired_at": None if exhausted else acquired_at,
            "lease_expires_at": None if exhausted else acquired_at + timedelta(seconds=DELIVERY_LEASE_SECONDS),
            "row_version": version + 1,
        }
        if exhausted:
            values["last_error"] = "上次尝试结果未知且已达到重试上限，请核对接收方记录后人工重放"
        else:
            values.update(signature_timestamp=timestamp, signature=signature)
        conditions = [
            model.tenant_id == tenant_id, model.id == delivery_id, model.row_version == version,
            model.status == record.status if manual else model.status.in_(SENDABLE_STATUSES),
            or_(model.lease_token.is_(None), model.lease_expires_at <= acquired_at),
            select(TenantNotificationChannelRecord.id).where(
                TenantNotificationChannelRecord.tenant_id == tenant_id,
                TenantNotificationChannelRecord.id == model.channel_id,
                or_(TenantNotificationChannelRecord.status == "active", model.event_type == CHANNEL_TEST_EVENT),
            ).exists(),
        ]
        if not manual:
            conditions.append(or_(model.next_attempt_at.is_(None), model.next_attempt_at <= now))
        # Commit enqueue/read transactions before CAS; commit ownership before any external I/O.
        self.session.commit()
        claimed = self.session.execute(update(model).where(*conditions).values(**values)
                                       .execution_options(synchronize_session=False))
        if claimed.rowcount != 1:
            self.session.rollback()
            return None
        self.audit.append("tenant_notification_delivery", delivery_id, "tenant_notification_delivery_claimed", actor_subject, {
            "tenant_id": tenant_id, "lease_token": None if exhausted else token,
            "attempt": attempt_count, "manual": manual, "exhausted": exhausted,
        })
        self.session.expire_all()
        snapshot = self._delivery(tenant_id, delivery_id)
        self.session.expunge(snapshot)
        self.session.commit()
        return snapshot

    def _owns_lease(self, record: TenantNotificationDeliveryRecord) -> bool:
        with Session(self.session.get_bind()) as check:
            return check.scalar(select(TenantNotificationDeliveryRecord.id).where(
                TenantNotificationDeliveryRecord.tenant_id == record.tenant_id,
                TenantNotificationDeliveryRecord.id == record.id,
                TenantNotificationDeliveryRecord.lease_token == record.lease_token,
                TenantNotificationDeliveryRecord.row_version == record.row_version,
                TenantNotificationDeliveryRecord.status.in_(SENDABLE_STATUSES),
                TenantNotificationDeliveryRecord.lease_expires_at > datetime.now(timezone.utc),
            )) is not None

    @staticmethod
    def _verify_frozen_delivery(record: TenantNotificationDeliveryRecord) -> None:
        config = record.transport_config_json or {}
        payload = record.payload_json
        if not isinstance(config, dict) or not isinstance(payload, dict):
            raise WebhookSecurityError("DELIVERY_SNAPSHOT_MISMATCH")
        if content_hash(record.payload_json) != record.payload_hash or content_hash(config) != record.channel_config_hash:
            raise WebhookSecurityError("DELIVERY_SNAPSHOT_MISMATCH")
        for key in ("endpoint_url", "delivery_mode", "secret_reference", "require_receipt", "channel_id"):
            if config.get(key) != getattr(record, key):
                raise WebhookSecurityError("DELIVERY_SNAPSHOT_MISMATCH")
        # 0117 backfills the explicit column; legacy 0114-0116 snapshots did not
        # contain this JSON key and are generation 1 by definition.
        if config.get("secret_generation", 1) != record.secret_generation:
            raise WebhookSecurityError("DELIVERY_SNAPSHOT_MISMATCH")
        if (payload.get("tenant_id") != record.tenant_id or payload.get("event") != record.event_type
                or not isinstance(payload.get("notification"), dict)
                or payload["notification"].get("id") != record.notification_id
                or record.idempotency_key != f"notification:{record.notification_id}:channel:{record.channel_id}"):
            raise WebhookSecurityError("DELIVERY_SNAPSHOT_MISMATCH")
        timeout = config.get("timeout_seconds")
        if not isinstance(timeout, int) or not 1 <= timeout <= 30:
            raise WebhookSecurityError("DELIVERY_TIMEOUT_INVALID")
        if not SECRET_REFERENCE_PATTERN.fullmatch(record.secret_reference):
            raise WebhookSecurityError("DELIVERY_SECRET_REFERENCE_INVALID")

    def _attempt_delivery(self, record: TenantNotificationDeliveryRecord, actor_subject: str, now: datetime,
                          manual: bool, redeliver: bool = False) -> TenantNotificationDeliveryRecord | None:
        record = self._claim_delivery(record, actor_subject, now, manual, redeliver)
        if record is None or record.lease_token is None:
            return record
        attempt_number = record.attempt_count
        status_code: int | None = None
        error: str | None = None
        receipt: dict = {}
        security_failure = False
        try:
            self._verify_frozen_delivery(record)
            self._resolve_secret(record.secret_reference, record.delivery_mode)
            if not self._owns_lease(record):
                return None
            if record.delivery_mode == "sandbox":
                sequence = list((record.transport_config_json or {}).get("sandbox_status_sequence") or [200])
                status_code = int(sequence[min(attempt_number - 1, len(sequence) - 1)])
                receipt = {
                    "verified": 200 <= status_code < 300,
                    "event_id": record.id if 200 <= status_code < 300 else None,
                    "acknowledged_at": now.isoformat() if 200 <= status_code < 300 else None,
                    "mode": "sandbox",
                }
                if not 200 <= status_code < 300:
                    error = f"沙箱端点返回 HTTP {status_code}"
            else:
                headers = {
                    "Content-Type": "application/json",
                    "X-Hengxin-Webhook-Id": record.id,
                    "X-Hengxin-Timestamp": record.signature_timestamp,
                    "X-Hengxin-Signature": f"sha256={record.signature}",
                    "Idempotency-Key": record.idempotency_key,
                }
                response = post_webhook(
                    record.endpoint_url, body=self._canonical_body(record.payload_json), headers=headers,
                    timeout=float(record.transport_config_json["timeout_seconds"]),
                    before_send=lambda: self._owns_lease(record),
                )
                status_code = response.status_code
                echoed_event_id = response.headers.get("x-hengxin-event-id")
                verified = not record.require_receipt or echoed_event_id == record.id
                receipt = {
                    "verified": verified, "event_id": echoed_event_id,
                    "acknowledged_at": now.isoformat() if verified and 200 <= status_code < 300 else None,
                    "response_hash": hashlib.sha256(response.content).hexdigest(), "mode": "live",
                    "connected_address": response.connected_address,
                }
                if 200 <= status_code < 300 and not verified:
                    error = "端点未返回匹配的 X-Hengxin-Event-Id 回执"
                elif not 200 <= status_code < 300:
                    error = f"端点返回 HTTP {status_code}"
        except WebhookSecurityError as exc:
            if exc.code == "DELIVERY_LEASE_LOST":
                return None
            security_failure = True
            error = f"Webhook 安全校验拒绝：{exc.code}"
        except Exception as exc:
            error = f"投递失败：{type(exc).__name__}"
        delivered = status_code is not None and 200 <= status_code < 300 and bool(receipt.get("verified"))
        retryable = not security_failure and (
            status_code is None or status_code in {408, 425, 429} or status_code >= 500
            or (200 <= status_code < 300 and not delivered)
        )
        finished_at = datetime.now(timezone.utc)
        history = deepcopy(record.delivery_history_json)
        last_error = None if delivered else error or "投递未获得有效回执"
        history[-1].update({
            "status_code": status_code, "outcome": "delivered" if delivered else "failed",
            "receipt_verified": bool(receipt.get("verified")), "error": last_error,
            "completed_at": finished_at.isoformat(),
        })
        if delivered:
            status, next_attempt_at = "delivered", None
        elif retryable and attempt_number < record.max_attempts:
            status = "retry_scheduled"
            next_attempt_at = now + timedelta(seconds=min(3600, 30 * (2 ** (attempt_number - 1))))
        else:
            status, next_attempt_at = "dead_letter", None
        model = TenantNotificationDeliveryRecord
        finalized = self.session.execute(update(model).where(
            model.tenant_id == record.tenant_id, model.id == record.id,
            model.lease_token == record.lease_token, model.row_version == record.row_version,
            model.status.in_(SENDABLE_STATUSES), model.lease_expires_at > finished_at,
        ).values(
            status=status, last_status_code=status_code, last_error=last_error, receipt_json=receipt,
            delivery_history_json=history, next_attempt_at=next_attempt_at,
            delivered_at=finished_at if delivered else record.delivered_at,
            lease_token=None, lease_owner=None, lease_acquired_at=None, lease_expires_at=None,
            row_version=model.row_version + 1,
        ).execution_options(synchronize_session=False))
        if finalized.rowcount != 1:
            self.session.rollback()
            return None
        self.audit.append("tenant_notification_delivery", record.id, "tenant_notification_delivery_attempted", actor_subject, {
            "tenant_id": record.tenant_id, "attempt": attempt_number, "manual": manual,
            "status": status, "status_code": status_code, "receipt_verified": bool(receipt.get("verified")),
            "payload_hash": record.payload_hash, "channel_config_hash": record.channel_config_hash,
        })
        self.session.commit()
        self.session.expire_all()
        result = self._delivery(record.tenant_id, record.id)
        self.session.expunge(result)
        self.session.commit()
        return result

    def _validate_channel(self, payload: dict) -> dict:
        mode = payload["delivery_mode"]
        endpoint = payload["endpoint_url"].strip()
        if mode == "sandbox":
            try:
                parsed = urlparse(endpoint)
            except ValueError as exc:
                raise NotificationDeliveryError("SANDBOX_ENDPOINT_INVALID", "沙箱渠道地址格式无效") from exc
            if parsed.scheme != "sandbox" or not (parsed.netloc or parsed.path):
                raise NotificationDeliveryError("SANDBOX_ENDPOINT_INVALID", "沙箱渠道地址必须使用 sandbox:// 标识")
        else:
            try:
                validate_endpoint(endpoint)
            except WebhookSecurityError as exc:
                raise NotificationDeliveryError("LIVE_ENDPOINT_INVALID", "正式渠道必须使用不含账号信息的公网 HTTPS 地址") from exc
        secret_reference = payload["secret_reference"].strip()
        if not SECRET_REFERENCE_PATTERN.fullmatch(secret_reference):
            raise NotificationDeliveryError("SECRET_REFERENCE_INVALID", "密钥必须使用 env:VARIABLE_NAME 引用，不能保存明文")
        if mode == "live" and not self.secret_provider.is_configured(secret_reference, mode=mode):
            raise NotificationDeliveryError("SECRET_NOT_CONFIGURED", "正式渠道引用的环境密钥尚未配置", 409)
        categories = sorted(set(value.strip() for value in payload.get("subscribed_categories", []) if value.strip()))
        roles = sorted(set(value.strip() for value in payload.get("recipient_roles", []) if value.strip()))
        if not categories:
            raise NotificationDeliveryError("CHANNEL_CATEGORIES_REQUIRED", "至少选择一个通知类别")
        sandbox_sequence = [int(value) for value in payload.get("sandbox_status_sequence", [200])]
        if not sandbox_sequence or any(value < 100 or value > 599 for value in sandbox_sequence):
            raise NotificationDeliveryError("SANDBOX_STATUS_INVALID", "沙箱状态序列必须是 100 至 599 的 HTTP 状态码")
        return {
            "name": payload["name"].strip(), "channel_type": "webhook", "delivery_mode": mode,
            "endpoint_url": endpoint, "secret_reference": secret_reference,
            "subscribed_categories_json": categories, "recipient_roles_json": roles,
            "minimum_severity": payload["minimum_severity"], "max_attempts": int(payload["max_attempts"]),
            "timeout_seconds": int(payload["timeout_seconds"]), "require_receipt": bool(payload["require_receipt"]),
            "sandbox_status_sequence_json": sandbox_sequence, "status": payload.get("status", "active"),
        }

    @staticmethod
    def _matches(channel: TenantNotificationChannelRecord, notification: NotificationRecord) -> bool:
        categories = set(channel.subscribed_categories_json or [])
        roles = set(channel.recipient_roles_json or [])
        return (
            ("*" in categories or notification.category in categories)
            and (not roles or notification.recipient_role in roles)
            and SEVERITY_RANK.get(notification.severity, 0) >= SEVERITY_RANK[channel.minimum_severity]
        )

    def _resolve_secret(self, reference: str, mode: str) -> str:
        try:
            return self.secret_provider.resolve(reference, mode=mode)
        except SecretProviderError as exc:
            raise NotificationDeliveryError(exc.code, str(exc), 409) from exc

    @staticmethod
    def _sign(timestamp: str, payload: dict, secret: str) -> str:
        return hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b"." +
                        NotificationDeliveryRepository._canonical_body(payload), hashlib.sha256).hexdigest()

    @staticmethod
    def _canonical_body(payload: dict) -> bytes:
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def _channel(self, tenant_id: str, channel_id: str) -> TenantNotificationChannelRecord:
        record = self.session.scalar(select(TenantNotificationChannelRecord).where(
            TenantNotificationChannelRecord.tenant_id == tenant_id,
            TenantNotificationChannelRecord.id == channel_id,
        ))
        if record is None:
            raise NotificationDeliveryError("CHANNEL_NOT_FOUND", "通知渠道不存在", 404)
        return record

    def _delivery(self, tenant_id: str, delivery_id: str) -> TenantNotificationDeliveryRecord:
        record = self.session.scalar(select(TenantNotificationDeliveryRecord).where(
            TenantNotificationDeliveryRecord.tenant_id == tenant_id,
            TenantNotificationDeliveryRecord.id == delivery_id,
        ))
        if record is None:
            raise NotificationDeliveryError("DELIVERY_NOT_FOUND", "通知投递记录不存在", 404)
        return record

    def _channel_view(self, record: TenantNotificationChannelRecord) -> dict:
        preflight = self._preflight_view(record)
        return {
            "id": record.id, "tenant_id": record.tenant_id, "name": record.name,
            "channel_type": record.channel_type, "delivery_mode": record.delivery_mode,
            "endpoint_url": record.endpoint_url, "secret_reference": record.secret_reference,
            "secret_generation": record.secret_generation,
            "subscribed_categories": deepcopy(record.subscribed_categories_json or []),
            "recipient_roles": deepcopy(record.recipient_roles_json or []),
            "minimum_severity": record.minimum_severity, "max_attempts": record.max_attempts,
            "timeout_seconds": record.timeout_seconds, "require_receipt": record.require_receipt,
            "sandbox_status_sequence": deepcopy(record.sandbox_status_sequence_json or []),
            "status": record.status, "created_by": record.created_by, "created_by_name": record.created_by_name,
            "row_version": record.row_version,
            "preflight_status": preflight["status"], "last_test_delivery_id": preflight["delivery_id"],
            "last_tested_at": preflight["tested_at"],
            "created_at": record.created_at.isoformat() if record.created_at else None,
            "updated_at": record.updated_at.isoformat() if record.updated_at else None,
        }

    def _preflight_view(self, record: TenantNotificationChannelRecord) -> dict:
        if record.delivery_mode != "live":
            return {"status": "not_required", "delivery_id": None, "tested_at": None}
        config_hash = content_hash(self._channel_snapshot(record))
        test = self.session.scalar(select(TenantNotificationDeliveryRecord).where(
            TenantNotificationDeliveryRecord.tenant_id == record.tenant_id,
            TenantNotificationDeliveryRecord.channel_id == record.id,
            TenantNotificationDeliveryRecord.event_type == CHANNEL_TEST_EVENT,
            TenantNotificationDeliveryRecord.channel_config_hash == config_hash,
        ).order_by(TenantNotificationDeliveryRecord.created_at.desc(), TenantNotificationDeliveryRecord.id.desc()).limit(1))
        if not test:
            return {"status": "required", "delivery_id": None, "tested_at": None}
        return {
            "status": "passed" if test.status == "delivered" else "failed",
            "delivery_id": test.id, "tested_at": (test.updated_at or test.created_at).isoformat(),
        }

    def _has_successful_preflight(self, tenant_id: str, channel_id: str, config_hash: str) -> bool:
        return self.session.scalar(select(TenantNotificationDeliveryRecord.id).where(
            TenantNotificationDeliveryRecord.tenant_id == tenant_id,
            TenantNotificationDeliveryRecord.channel_id == channel_id,
            TenantNotificationDeliveryRecord.event_type == CHANNEL_TEST_EVENT,
            TenantNotificationDeliveryRecord.channel_config_hash == config_hash,
            TenantNotificationDeliveryRecord.status == "delivered",
        ).limit(1)) is not None

    @staticmethod
    def _channel_snapshot(record: TenantNotificationChannelRecord) -> dict:
        return {
            "channel_id": record.id, "channel_type": record.channel_type,
            "delivery_mode": record.delivery_mode, "endpoint_url": record.endpoint_url,
            "secret_reference": record.secret_reference, "require_receipt": record.require_receipt,
            "secret_generation": record.secret_generation,
            "timeout_seconds": record.timeout_seconds,
            "sandbox_status_sequence": list(record.sandbox_status_sequence_json or [200]),
        }

    @staticmethod
    def _channel_snapshot_from_config(channel_id: str, config: dict, secret_generation: int = 1) -> dict:
        return {
            "channel_id": channel_id, "channel_type": config["channel_type"],
            "delivery_mode": config["delivery_mode"], "endpoint_url": config["endpoint_url"],
            "secret_reference": config["secret_reference"], "require_receipt": config["require_receipt"],
            "secret_generation": secret_generation,
            "timeout_seconds": config["timeout_seconds"],
            "sandbox_status_sequence": list(config["sandbox_status_sequence_json"] or [200]),
        }

    @staticmethod
    def _delivery_view(record: TenantNotificationDeliveryRecord) -> dict:
        return {
            "id": record.id, "tenant_id": record.tenant_id, "channel_id": record.channel_id,
            "notification_id": record.notification_id, "idempotency_key": record.idempotency_key,
            "event_type": record.event_type, "endpoint_url": record.endpoint_url,
            "delivery_mode": record.delivery_mode, "secret_reference": record.secret_reference,
            "secret_generation": record.secret_generation,
            "payload": deepcopy(record.payload_json), "payload_hash": record.payload_hash,
            "channel_config_hash": record.channel_config_hash, "signature_timestamp": record.signature_timestamp,
            "signature": record.signature,
            "signature_headers": {
                "X-Hengxin-Webhook-Id": record.id, "X-Hengxin-Timestamp": record.signature_timestamp,
                "X-Hengxin-Signature": f"sha256={record.signature}", "Idempotency-Key": record.idempotency_key,
            },
            "attempt_count": record.attempt_count, "max_attempts": record.max_attempts,
            "status": record.status, "last_status_code": record.last_status_code, "last_error": record.last_error,
            "next_attempt_at": record.next_attempt_at.isoformat() if record.next_attempt_at else None,
            "history": deepcopy(record.delivery_history_json or []), "receipt": deepcopy(record.receipt_json or {}),
            "manual_redelivery_count": record.manual_redelivery_count,
            "delivered_at": record.delivered_at.isoformat() if record.delivered_at else None,
            "row_version": record.row_version,
            "created_at": record.created_at.isoformat() if record.created_at else None,
            "updated_at": record.updated_at.isoformat() if record.updated_at else None,
        }

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    @classmethod
    def _age_seconds(cls, started_at: datetime, ended_at: datetime) -> float:
        return max(0.0, (cls._as_utc(ended_at) - cls._as_utc(started_at)).total_seconds())
