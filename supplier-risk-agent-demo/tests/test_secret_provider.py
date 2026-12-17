from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from backend.secret_provider import EnvironmentSecretProvider, SecretProviderError, build_secret_provider, secret_provider_status


def test_environment_provider_resolves_only_referenced_variables_and_sandbox_fallback():
    provider = EnvironmentSecretProvider({"WEBHOOK_PRIMARY": "primary-value", "UNRELATED": "do-not-read"})
    assert provider.is_configured("env:WEBHOOK_PRIMARY", mode="live")
    assert provider.resolve("env:WEBHOOK_PRIMARY", mode="live") == "primary-value"
    assert provider.is_configured("env:WEBHOOK_MISSING", mode="sandbox")
    assert provider.resolve("env:WEBHOOK_MISSING", mode="sandbox") == "sandbox-notification-secret"
    with pytest.raises(SecretProviderError) as error:
        provider.resolve("env:WEBHOOK_MISSING", mode="live")
    assert error.value.code == "SECRET_NOT_CONFIGURED"
    assert "WEBHOOK_MISSING" not in str(error.value)


@pytest.mark.parametrize("reference", ["plain-secret", "env:x", "env:lower_case", "env:WEBHOOK-KEY", "env:"])
def test_environment_provider_rejects_non_governed_references(reference):
    provider = EnvironmentSecretProvider({})
    with pytest.raises(SecretProviderError) as error:
        provider.is_configured(reference, mode="live")
    assert error.value.code == "SECRET_REFERENCE_INVALID"


def test_provider_selection_fails_closed_for_uninstalled_backends():
    with patch.dict(os.environ, {"WEBHOOK_SECRET_PROVIDER": "vault"}):
        with pytest.raises(SecretProviderError) as error:
            build_secret_provider()
    assert error.value.code == "SECRET_PROVIDER_UNSUPPORTED"


def test_default_provider_is_environment_without_logging_secret_value():
    with patch.dict(os.environ, {"WEBHOOK_SECRET_PROVIDER": "env", "WEBHOOK_PRIMARY": "private-value"}):
        provider = build_secret_provider()
        assert provider.resolve("env:WEBHOOK_PRIMARY", mode="live") == "private-value"


def test_provider_status_is_non_sensitive_and_marks_environment_as_degraded():
    with patch.dict(os.environ, {"WEBHOOK_SECRET_PROVIDER": "env", "WEBHOOK_PRIMARY": "do-not-return"}):
        status = secret_provider_status()
    assert status == {
        "provider": "environment",
        "state": "degraded",
        "configured": True,
        "production_ready": False,
        "reason": "development_provider",
    }
    assert "do-not-return" not in str(status)


def test_provider_status_blocks_unknown_provider():
    with patch.dict(os.environ, {"WEBHOOK_SECRET_PROVIDER": "vault"}):
        status = secret_provider_status()
    assert status["state"] == "blocked"
    assert status["provider"] == "vault"
