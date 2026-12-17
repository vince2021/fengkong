"""Secret resolution boundary for outbound webhook signing.

The application persists references and generations only. Concrete providers
resolve the secret at send time and must never return it in an API or audit
payload.
"""
from __future__ import annotations

from collections.abc import Mapping
import os
import re
from typing import Protocol


SECRET_REFERENCE_PATTERN = re.compile(r"^env:[A-Z][A-Z0-9_]{2,127}$")
SUPPORTED_PROVIDER_NAMES = {"", "env", "environment"}


class SecretProviderError(ValueError):
    def __init__(self, code: str, message: str = "密钥不可用") -> None:
        super().__init__(message)
        self.code = code


class SecretProvider(Protocol):
    def is_configured(self, reference: str, *, mode: str) -> bool:
        """Return whether the referenced secret can be resolved now."""

    def resolve(self, reference: str, *, mode: str) -> str:
        """Resolve a signing secret without persisting or logging its value."""


class EnvironmentSecretProvider:
    """Development/default provider backed by process environment variables."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self.environ = environ if environ is not None else os.environ

    @staticmethod
    def validate_reference(reference: str) -> str:
        normalized = reference.strip()
        if not SECRET_REFERENCE_PATTERN.fullmatch(normalized):
            raise SecretProviderError("SECRET_REFERENCE_INVALID", "密钥必须使用 env:VARIABLE_NAME 引用")
        return normalized

    def is_configured(self, reference: str, *, mode: str) -> bool:
        normalized = self.validate_reference(reference)
        return mode == "sandbox" or bool(self.environ.get(normalized[4:]))

    def resolve(self, reference: str, *, mode: str) -> str:
        normalized = self.validate_reference(reference)
        value = self.environ.get(normalized[4:])
        if value:
            return value
        if mode == "sandbox":
            return "sandbox-notification-secret"
        raise SecretProviderError("SECRET_NOT_CONFIGURED", "正式渠道引用的环境密钥不可用")


def build_secret_provider() -> SecretProvider:
    """Build the configured provider; external providers are explicit extensions.

    Until a KMS/Vault adapter is installed, silently falling back to env for a
    different provider name would make a production deployment look secure
    while using the wrong source, so unsupported names fail closed.
    """
    provider = configured_provider_name()
    if provider in {"", "env", "environment"}:
        return EnvironmentSecretProvider()
    raise SecretProviderError("SECRET_PROVIDER_UNSUPPORTED", f"未安装通知密钥提供方：{provider}")


def configured_provider_name() -> str:
    return os.getenv("WEBHOOK_SECRET_PROVIDER", "env").strip().lower()


def secret_provider_status() -> dict[str, object]:
    """Return a non-sensitive provider readiness summary for health endpoints."""
    configured = configured_provider_name()
    if configured not in SUPPORTED_PROVIDER_NAMES:
        return {
            "provider": configured or "unknown",
            "state": "blocked",
            "configured": False,
            "production_ready": False,
            "reason": "provider_not_installed",
        }
    return {
        "provider": "environment",
        "state": "degraded",
        "configured": True,
        "production_ready": False,
        "reason": "development_provider",
    }


def validate_secret_provider_configuration() -> None:
    """Fail at startup for a provider name that the process cannot service."""
    status = secret_provider_status()
    if status["state"] == "blocked":
        raise RuntimeError(f"WEBHOOK_SECRET_PROVIDER 配置不可用：{status['provider']}")
