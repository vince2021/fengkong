from pathlib import Path


DOCKERIGNORE = Path(__file__).resolve().parents[1] / ".dockerignore"


def test_build_context_excludes_local_data_and_release_materials():
    entries = {line.strip() for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")}
    assert "*.db" in entries
    assert "*.sqlite" in entries
    assert "*.sqlite3" in entries
    assert "output/" in entries
    assert "customer-evidence-run/" in entries
    assert "release-evidence/" in entries
    assert "customer-review-handoff/" in entries


def test_build_context_excludes_private_key_extensions():
    entries = {line.strip() for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")}
    assert "*.pem" in entries
    assert "*.key" in entries
