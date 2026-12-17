from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.database import validate_database_configuration, validate_development_seed_configuration


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_KEYS = (
    "APP_ENV", "AUTH_MODE", "DATABASE_URL", "AUTO_CREATE_SCHEMA",
    "OIDC_ISSUER", "OIDC_JWKS_URL", "OIDC_AUDIENCE", "WEBHOOK_SECRET_PROVIDER",
)


class StartupConfigurationTest(unittest.TestCase):
    def _run(self, arguments: list[str], config: dict[str, str]) -> subprocess.CompletedProcess[str]:
        environment = {key: value for key, value in os.environ.items() if key not in CONFIG_KEYS}
        return subprocess.run(
            [sys.executable, *arguments], cwd=PROJECT_ROOT, env={**environment, **config},
            capture_output=True, text=True, timeout=30, check=False,
        )

    def test_default_configuration_is_production_oidc_without_automatic_schema(self) -> None:
        result = self._run(["-c", "import json; from backend.security import APP_ENV, AUTH_MODE; from backend.database import AUTO_CREATE_SCHEMA; print(json.dumps([APP_ENV, AUTH_MODE, AUTO_CREATE_SCHEMA]))"], {})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ["production", "oidc", "false"])

    def test_missing_or_partial_auth_configuration_refuses_startup_without_database_write(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "untouched.db"
            for config in ({}, {"AUTH_MODE": "dev"}, {"APP_ENV": "development"}, {"APP_ENV": "prod", "AUTH_MODE": "dev"}):
                with self.subTest(config=config):
                    result = self._run(["-c", "import backend.main"], {"DATABASE_URL": f"sqlite:///{target}", **config})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("RuntimeError", result.stderr)
                    self.assertFalse(target.exists())

    def test_application_import_and_health_request_never_create_schema(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "untouched.db"
            config = {"APP_ENV": "development", "AUTH_MODE": "dev", "DATABASE_URL": f"sqlite:///{target}"}
            result = self._run(["-c", "from backend.main import app; from fastapi.testclient import TestClient; assert TestClient(app).get('/api/v1/health').status_code == 200"], config)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(target.exists())
            for value in ("true", "1", "", "flase"):
                with self.subTest(value=value):
                    result = self._run(["-c", "import backend.main"], {**config, "AUTO_CREATE_SCHEMA": value})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("AUTO_CREATE_SCHEMA", result.stderr)
                    self.assertFalse(target.exists())

    def test_production_oidc_startup_rejects_development_bearer_tokens(self) -> None:
        result = self._run(["-c", "from backend.main import app; from fastapi.testclient import TestClient; response = TestClient(app).get('/api/v1/auth/me', headers={'Authorization': 'Bearer dev-admin'}); assert response.status_code == 401, response.text"], {
            "DATABASE_URL": "sqlite:///:memory:", "OIDC_ISSUER": "https://identity.example.com/realm",
            "OIDC_JWKS_URL": "https://identity.example.com/realm/jwks",
        })
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unknown_secret_provider_refuses_startup(self) -> None:
        result = self._run(["-c", "import backend.main"], {
            "DATABASE_URL": "sqlite:///:memory:",
            "OIDC_ISSUER": "https://identity.example.com/realm",
            "OIDC_JWKS_URL": "https://identity.example.com/realm/jwks",
            "WEBHOOK_SECRET_PROVIDER": "vault",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("WEBHOOK_SECRET_PROVIDER", result.stderr)

    def test_auto_schema_flag_fails_closed(self) -> None:
        validate_database_configuration("false")
        for value in ("true", "", "1", "False", "flase"):
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "Alembic"):
                validate_database_configuration(value)

    def test_development_seed_requires_explicit_nondefault_target(self) -> None:
        for config in (
            {}, {"APP_ENV": "production", "DATABASE_URL": "sqlite:///:memory:"},
            {"APP_ENV": "development"},
            {"APP_ENV": "development", "DATABASE_URL": "sqlite:///data/platform.db"},
            {"APP_ENV": "development", "DATABASE_URL": f"sqlite:///{PROJECT_ROOT / 'data' / 'platform.db'}"},
            {"APP_ENV": "development", "DATABASE_URL": "sqlite:///file:data/platform.db?mode=rw&uri=true"},
        ):
            with self.subTest(config=config), patch.dict(os.environ, config, clear=True), self.assertRaises(RuntimeError):
                validate_development_seed_configuration()
        with patch.dict(os.environ, {"APP_ENV": "development", "DATABASE_URL": "sqlite:///:memory:"}, clear=True):
            validate_development_seed_configuration()

    def test_seed_cli_rejects_production_before_opening_database(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "untouched.db"
            for module in ("scripts.seed_tenant_registry", "scripts.seed_counterparties", "scripts.seed_indicators", "scripts.seed_rule_center"):
                with self.subTest(module=module):
                    result = self._run(["-m", module], {"DATABASE_URL": f"sqlite:///{target}"})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("APP_ENV=development", result.stderr)
                    self.assertFalse(target.exists())

    def test_migrated_development_seed_is_idempotent_and_does_not_change_schema(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "isolated.db"
            config = {"APP_ENV": "development", "AUTH_MODE": "dev", "DATABASE_URL": f"sqlite:///{target}"}
            migrated = self._run(["-m", "alembic", "upgrade", "head"], config)
            self.assertEqual(migrated.returncode, 0, migrated.stderr)
            with sqlite3.connect(target) as connection:
                schema = connection.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
                revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
            for _ in range(2):
                for module in ("scripts.seed_tenant_registry", "scripts.seed_counterparties"):
                    seeded = self._run(["-m", module], config)
                    self.assertEqual(seeded.returncode, 0, seeded.stderr)
            with sqlite3.connect(target) as connection:
                self.assertEqual(schema, connection.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall())
                self.assertEqual(revision, connection.execute("SELECT version_num FROM alembic_version").fetchone())
                self.assertGreater(connection.execute("SELECT count(*) FROM counterparties").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
