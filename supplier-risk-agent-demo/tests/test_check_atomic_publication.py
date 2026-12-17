from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import sys

import pytest

from scripts import check_atomic_publication as check
from scripts.intake_customer_evidence import AtomicPublicationError


def test_probe_uses_private_temporary_directory_and_cleans_up(tmp_path):
    marker = tmp_path / "existing"
    marker.write_text("preserved")
    result = check.inspect_publication(tmp_path)
    assert result == {"probe": "atomic_publication", "status": "configured", "release_authorized": False,
                      "customer_environment_verified": False, "reason_code": None}
    assert marker.read_text() == "preserved"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["existing"]


@pytest.mark.parametrize("error,reason", [(errno.ENOSYS, "publication_not_supported"), (errno.EACCES, "publication_io_failed")])
def test_probe_reports_fixed_failure_and_removes_temporary_data(tmp_path, monkeypatch, error, reason):
    def fail(*args):
        raise AtomicPublicationError(error)
    monkeypatch.setattr(check, "_publish_directory_exclusive", fail)
    result = check.inspect_publication(tmp_path)
    assert result["status"] == "blocked" and result["reason_code"] == reason
    assert str(tmp_path) not in json.dumps(result)
    assert not list(tmp_path.iterdir())


def test_probe_detects_unsafe_overwrite_implementation(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "_publish_directory_exclusive", os.replace)
    result = check.inspect_publication(tmp_path)
    assert result["status"] == "blocked" and result["reason_code"] == "publication_overwrite_not_blocked"
    assert not list(tmp_path.iterdir())


def test_probe_rejects_relative_or_symlink_parent(tmp_path):
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    assert check.inspect_publication(alias)["reason_code"] == "publication_parent_invalid"
    assert check.inspect_publication(Path("relative"))["reason_code"] == "publication_parent_invalid"


def test_cli_does_not_emit_parent_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["check_atomic_publication", "--parent", str(tmp_path)])
    assert check.main() == 0
    output = capsys.readouterr().out
    assert json.loads(output)["status"] == "configured"
    assert str(tmp_path) not in output
