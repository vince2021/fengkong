from pathlib import Path


COMPOSE = Path(__file__).resolve().parents[1] / "compose.yaml"


def test_postgres_is_loopback_bound_and_credentials_are_overridable():
    text = COMPOSE.read_text(encoding="utf-8")
    assert '"127.0.0.1:5432:5432"' in text
    assert '"5432:5432"' not in text
    for key in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        assert f"${{{key}:-" in text


def test_api_and_migration_use_the_same_parameterized_database_url():
    text = COMPOSE.read_text(encoding="utf-8")
    expected = "postgresql+psycopg://${POSTGRES_USER:-risk_user}:${POSTGRES_PASSWORD:-risk_password}@postgres:5432/${POSTGRES_DB:-risk_platform}"
    assert text.count(f"DATABASE_URL: {expected}") == 2
    assert "AUTO_CREATE_SCHEMA: \"false\"" in text


def test_dual_source_overlay_requires_independent_anchors_and_mounts_only_api_evidence():
    text = COMPOSE.with_name("deploy").joinpath("compose.dual-source-evidence.yaml").read_text()
    assert [line.strip() for line in text.splitlines() if line.startswith("  ") and not line.startswith("   ")] == ["api:"]
    assert "PILOT_FINAL_ACCEPTANCE_POLICY: dual_source" in text
    for key in (
        "PILOT_RELEASE_TRUST_DIRECTORY_HASH", "PILOT_FINAL_ACCEPTANCE_TRUST_DIRECTORY_HASH",
        "PILOT_FINAL_DELIVERY_SUMMARY_SHA256", "PILOT_DUAL_SOURCE_EVIDENCE_DIR",
    ):
        assert f"${{{key}:?" in text
    assert "target: /app/release-evidence" in text
    assert "read_only: true" in text
    assert "create_host_path: false" in text
    from scripts.receive_final_signoff import SIGNATURE_FILE
    assert f"PILOT_FINAL_ACCEPTANCE_SIGNATURE_PATH: /app/release-evidence/{SIGNATURE_FILE}" in text
