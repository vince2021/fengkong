from pathlib import Path


CHECKLIST = Path(__file__).resolve().parents[1] / "docs" / "customer-evidence-handoff-checklist.md"


def test_customer_handoff_checklist_covers_required_external_inputs():
    text = CHECKLIST.read_text(encoding="utf-8")
    for phrase in (
        "批准执行的 40 位 commit SHA",
        "CUSTOMER_EVIDENCE_CONFIG_PATH",
        "CUSTOMER_EVIDENCE_TRUST_PATH",
        "mode=check",
        "mode=execute",
        "authorize_backup=true",
        "execution receipt",
        "独立复核",
    ):
        assert phrase in text


def test_customer_handoff_checklist_does_not_contain_assignments_or_credentials():
    text = CHECKLIST.read_text(encoding="utf-8")
    assert "DATABASE_URL=" not in text
    assert "EVIDENCE_ED25519_PRIVATE_KEY=" not in text
    assert "CUSTOMER_OIDC_OPERATOR_PASSWORD=" not in text
    assert "-----BEGIN" not in text
    assert "customer-evidence-run/" not in text
