import json
from pathlib import Path

import pytest

from scripts.customer_evidence_runner import validate_config


TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "docs" / "evidence-templates"


def test_evidence_templates_are_valid_json_and_not_envelopes():
    paths = sorted(TEMPLATE_DIR.glob("*.json"))
    assert len(paths) >= 10
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(payload, dict)
        assert "envelope_version" not in payload
        assert "signature" not in payload or isinstance(payload["signature"], dict)


def test_evidence_templates_contain_no_private_key_material_or_connection_secret():
    for path in TEMPLATE_DIR.glob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert "-----BEGIN" not in text
        assert "EVIDENCE_ED25519_PRIVATE_KEY=\"" not in text
        assert "postgresql://user:password@" not in text
        assert "postgresql+psycopg://user:password@" not in text


def test_runner_template_is_rejected_by_execution_config_validator():
    template = json.loads((TEMPLATE_DIR / "customer-evidence-runner-config-v1.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        validate_config(template)
