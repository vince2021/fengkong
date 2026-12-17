from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "platform-quality.yml"
CUSTOMER_WORKFLOWS = tuple(Path(__file__).resolve().parents[2] / ".github" / "workflows" / name for name in (
    "customer-evidence.yml", "customer-release-resume.yml", "customer-final-delivery.yml"))


def test_quality_workflow_checks_backend_dependency_health():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "name: Verify Python Dependency Health" in text
    assert "run: python -m pip check" in text


def test_quality_workflow_covers_supported_python_runtime_matrix():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "python-runtime-matrix:" in text
    assert "python-version: ['3.12', '3.14']" in text
    assert "run: python -m compileall -q backend rating rules scripts migrations services" in text
    assert "tests/test_customer_evidence_ci.py" in text
    assert "tests/test_evidence_templates_contract.py" in text


def test_customer_workflows_check_runtime_dependencies_before_execution():
    for path in CUSTOMER_WORKFLOWS:
        text = path.read_text(encoding="utf-8")
        install = text.index("run: python -m pip install -r requirements.txt")
        check = text.index("run: python -m pip check", install)
        assert check > install


def test_quality_workflow_audits_frontend_production_dependencies():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "name: Audit Production Dependencies" in text
    assert "run: npm audit --omit=dev --audit-level=high" in text
