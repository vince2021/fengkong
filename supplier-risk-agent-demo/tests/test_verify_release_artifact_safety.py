from __future__ import annotations

import json
import base64

from scripts.verify_release_artifact_safety import main, verify_artifacts


def write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_safe_release_artifacts_pass(tmp_path):
    readiness = tmp_path / "readiness.json"
    bundle = tmp_path / "bundle.json"
    write_json(readiness, {"evidence_dir": "evidence-dir", "checks": [{"path": "oidc-e2e.json"}]})
    write_json(bundle, {"status": "passed", "artifacts": {"readiness_report_hash": "a" * 64}})

    result = verify_artifacts({"readiness": readiness, "bundle": bundle})

    assert result["status"] == "passed"
    assert result["failures"] == []


def test_public_ed25519_base64_is_not_misclassified_as_an_absolute_path(tmp_path):
    artifact = tmp_path / "signed.json"
    signature = {"algorithm": "ED25519-SHA256-CANONICAL-JSON", "public_key": base64.b64encode(b"\xff" * 32).decode(),
                 "value": base64.b64encode(b"\xff" * 64).decode()}
    write_json(artifact, {"signature": signature})
    assert verify_artifacts({"signed": artifact})["status"] == "passed"
    signature["value"] = "/private/actual-path"
    write_json(artifact, {"signature": signature})
    assert verify_artifacts({"signed": artifact})["status"] == "blocked"
    signature["value"] = base64.b64encode(b"\xff" * 32).decode()  # wrong signature length
    write_json(artifact, {"signature": signature})
    assert verify_artifacts({"signed": artifact})["status"] == "blocked"


def test_absolute_paths_and_sensitive_keys_are_blocked(tmp_path):
    artifact = tmp_path / "unsafe.json"
    write_json(
        artifact,
        {
            "evidence_dir": "/private/customer/evidence",
            "provenance": {"client_secret": "should-not-be-here"},
        },
    )

    result = verify_artifacts({"readiness": artifact})

    assert result["status"] == "blocked"
    assert any("绝对路径" in failure for failure in result["failures"])
    assert any("敏感字段键" in failure for failure in result["failures"])
    assert "should-not-be-here" not in json.dumps(result, ensure_ascii=False)
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)


def test_invalid_json_is_blocked_without_echoing_path(tmp_path):
    artifact = tmp_path / "invalid.json"
    artifact.write_text("not-json", encoding="utf-8")

    result = verify_artifacts({"bundle": artifact})

    assert result["status"] == "blocked"
    assert "无法读取" in result["failures"][0]
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)


def test_cli_rejects_duplicate_kind_without_echoing_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv",
        [
            "verify_release_artifact_safety",
            "--artifact",
            f"readiness={tmp_path / 'one.json'}",
            "--artifact",
            f"readiness={tmp_path / 'two.json'}",
            "--strict",
        ],
    )

    assert main() == 1
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "invalid"
    assert "唯一 KIND=PATH" in output["failures"][0]
    assert str(tmp_path) not in json.dumps(output, ensure_ascii=False)
