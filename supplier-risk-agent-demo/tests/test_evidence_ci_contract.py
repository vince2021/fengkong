from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "platform-quality.yml"


def test_workflow_exposes_trusted_directory_inputs_and_retains_evidence():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    # Changes to the two source-of-truth customer delivery workflows must
    # enter the same quality gate; otherwise a gate implementation change can
    # silently bypass the platform regression workflow.
    assert "      - '.github/workflows/customer-evidence.yml'" in workflow
    assert "      - '.github/workflows/customer-final-delivery.yml'" in workflow
    assert "trusted_signing_directory:" in workflow
    assert "trusted_directory_hash:" in workflow
    assert "--trusted-key-directory" in workflow
    assert "--expected-trust-directory-hash" in workflow
    assert "fromJSON(inputs.release_options || '{}').require_independent_review" in workflow
    assert "fromJSON(inputs.release_options || '{}').release_review_receipt" in workflow
    assert "--require-independent-review" in workflow
    assert "fromJSON(inputs.release_options || '{}').customer_evidence_dir" in workflow
    assert "workspace-smoke.json" in workflow
    assert "fromJSON(inputs.release_options || '{}').customer_intake_manifest" in workflow
    assert "--require-intake-manifest" in workflow
    assert "run_customer_preflight:" in workflow
    assert "customer_pilot_preflight" in workflow
    assert "preflight_probe_database:" in workflow
    assert "fromJSON(inputs.release_options || '{}').preflight_probe_oidc" in workflow
    assert "require_bundle_verification:" in workflow
    assert "fromJSON(inputs.release_options || '{}').release_bundle_verification" in workflow
    assert "python -m scripts.verify_release_bundle" not in workflow
    assert "--require-bundle-verification" in workflow
    assert "release-bundle-verification" in workflow
    assert "require_archive_manifest:" in workflow
    assert "fromJSON(inputs.release_options || '{}').release_archive_id" in workflow
    assert "python -m scripts.release_bundle_archive" not in workflow
    assert "--require-archive-manifest" in workflow
    assert "release-archive-manifest" in workflow
    assert "inputs.require_archive_manifest == true" in workflow
    assert "--require-bundle-verification" in workflow
    assert "customer_pilot_release" in workflow
    assert "Assemble Release Evidence Bundle and Archive" in workflow
    assert "--bundle-output release-evidence/release-bundle-verification.json" in workflow
    assert "--require-archive" in workflow
    assert "verify_release_artifact_safety" in workflow
    assert "Verify Readiness Artifact Safety" in workflow
    assert "Verify Release Artifact Safety" in workflow
    assert "Reconcile Release Evidence" in workflow
    assert "scripts.reconcile_release_evidence" in workflow
    assert "release-evidence-reconciliation" in workflow
    assert '--expected-trust-directory-hash "$TRUSTED_DIRECTORY_HASH"' in workflow
    assert 'args+=(--evidence-dir "../$CUSTOMER_EVIDENCE_DIR")' in workflow
    assert 'args+=(--require-signed-preflight)' in workflow
    assert "--expected-commit-sha \"$GITHUB_SHA\"" in workflow
    assert "python -m scripts.release_workflow_context" in workflow
    assert "RELEASE_BATCH_ID: ${{ needs.pilot-readiness.outputs.release_batch_id }}" in workflow
    assert "--release-batch-id \"$RELEASE_BATCH_ID\"" in workflow
    assert "DATABASE_EXPECTED_MIGRATION_HEAD" in workflow
    assert "PILOT_DATABASE_MIGRATION_HEAD" in workflow
    assert "deployment-identity-evidence-v1" in workflow
    assert "deployment-identity-report" in workflow
    assert "docker image inspect" in workflow
    assert "deployment-identity.json" in workflow
    assert "DEPLOYMENT_EXPECTED_IMAGE_DIGEST" in workflow
    assert "PILOT_DEPLOYMENT_IMAGE_DIGEST" in workflow
    assert "PILOT_DEPLOYMENT_COMMIT_SHA" in workflow
    assert "PILOT_DEPLOYMENT_MIGRATION_HEAD" in workflow
    assert "fromJSON(inputs.release_options || '{}').preflight_probe_runtime_identity" in workflow
    assert "PILOT_RUNTIME_IDENTITY_URL" in workflow
    assert "--probe-runtime-identity" in workflow
    assert "fromJSON(inputs.release_options || '{}').capture_runtime_identity_evidence" in workflow
    assert "Capture Runtime Identity Evidence" in workflow
    assert "runtime-identity-observation.json" in workflow
    assert 'runtime-identity=release-evidence/runtime-identity-observation.json' in workflow
    assert "--runtime-identity-observation release-evidence/runtime-identity-observation.json" in workflow
    assert "fromJSON(inputs.release_options || '{}').customer_custody_manifest" in workflow
    assert "--custody-manifest" in workflow
    assert "customer-artifact-custody" in workflow
    assert "fromJSON(inputs.release_options || '{}').customer_execution_receipt" in workflow
    assert "--customer-execution-receipt" in workflow
    assert "fromJSON(inputs.release_options || '{}').customer_execution_chain" in workflow
    assert "--customer-execution-chain" in workflow
    assert "fromJSON(inputs.release_options || '{}').customer_rehearsal_verification" in workflow
    assert "--customer-rehearsal-verification" in workflow
    assert "customer-rehearsal-verification" in workflow
    assert "fromJSON(inputs.release_options || '{}').customer_acceptance" in workflow
    assert "--customer-acceptance" in workflow
    assert "fromJSON(inputs.release_options || '{}').customer_acceptance_sla_policy" in workflow
    assert "--customer-acceptance-sla-policy" in workflow
    assert "customer-acceptance-sla-policy" in workflow
    assert "Upload Customer Acceptance SLA Policy" in workflow
    assert "fromJSON(inputs.release_options || '{}').require_customer_acceptance" in workflow
    assert "--require-customer-acceptance" in workflow
    assert "fromJSON(inputs.release_options || '{}').required_customer_checks" in workflow
    assert "--require-customer-check" in workflow
    assert "fromJSON(inputs.release_options || '{}').require_signed_preflight" in workflow
    assert "--require-signed-preflight" in workflow
    assert "fromJSON(inputs.release_options || '{}').require_intake_evidence_binding" in workflow
    assert "--require-intake-evidence-binding" in workflow
    assert "customer-execution-chain" in workflow
    assert "Upload Customer Execution Receipt" in workflow
    assert "customer-execution-receipt" in workflow
    assert "Upload Release Review Receipt" in workflow
    assert "release-review-receipt" in workflow
    assert '--artifact review-receipt="../$RELEASE_REVIEW_RECEIPT"' in workflow
    assert "Upload Customer Pilot Preflight" in workflow
    assert "customer-pilot-preflight" in workflow
    assert "Upload Customer Intake Manifest" in workflow
    assert "customer-intake-manifest" in workflow
    assert "Upload Trusted Signing Directory" in workflow
    assert "trusted-signing-directory" in workflow
    assert '--artifact intake-manifest="../$CUSTOMER_INTAKE_MANIFEST"' in workflow
    assert '--artifact trust-directory="../$TRUSTED_SIGNING_DIRECTORY"' in workflow
    assert '--intake-manifest "../$CUSTOMER_INTAKE_MANIFEST"' in workflow
    assert '--trust-directory "../$TRUSTED_SIGNING_DIRECTORY"' in workflow
    assert "fromJSON(inputs.release_options || '{}').release_event_log" in workflow
    assert "--release-event-log" in workflow
    assert "release-event-log" in workflow
    assert "release_tenant_id:" in workflow
    assert "--tenant-id" in workflow
    assert "fromJSON(inputs.release_options || '{}').release_retention_until" in workflow
    assert "--retention-until" in workflow
    assert "fromJSON(inputs.release_options || '{}').release_retention_policy_ref" in workflow
    assert "--retention-policy-ref" in workflow
    assert "--expected-tenant-id" in workflow
    assert "EVIDENCE_TENANT_ID" in workflow
    assert "PILOT_DATABASE_ROLE" in workflow
    assert "PILOT_DATABASE_TENANT_SETTING" in workflow
    assert workflow.count("python -m pip install -r requirements.txt") >= 3
    assert "cache-dependency-path: supplier-risk-agent-demo/requirements.txt" in workflow
    assert workflow.count("retention-days: 30") >= 5


def test_trust_directory_template_is_explicitly_non_secret():
    template = Path(__file__).resolve().parents[1] / "docs" / "evidence-templates" / "evidence-signing-key-directory-v1.json"
    content = template.read_text(encoding="utf-8")
    assert "<base64-ed25519-public-key>" in content
    assert "private" not in content.lower()


def test_reconciliation_template_is_hash_only():
    template = Path(__file__).resolve().parents[1] / "docs" / "evidence-templates" / "release-evidence-reconciliation-v1.json"
    content = template.read_text(encoding="utf-8")
    assert "reconciliation_hash" in content
    assert "password" not in content.lower()
    assert "token" not in content.lower()


def test_customer_acceptance_template_is_hash_only():
    template = Path(__file__).resolve().parents[1] / "docs" / "evidence-templates" / "customer-pilot-acceptance-v1.json"
    content = template.read_text(encoding="utf-8")
    assert "acceptance_hash" in content
    assert "artifact_hashes" in content
    assert "token" not in content.lower()
    assert "password" not in content.lower()


def test_customer_acceptance_sla_policy_template_remains_unapproved():
    template = Path(__file__).resolve().parents[1] / "docs" / "evidence-templates" / "customer-acceptance-sla-policy-v1.json"
    content = template.read_text(encoding="utf-8")
    assert '"status": "draft"' in content
    assert '"submission_hours": 0' in content
    assert '"remediation_hours": 0' in content


def test_production_scope_binding_is_present_in_release_contracts():
    root = Path(__file__).resolve().parents[1]
    for name in ("verify_release_bundle.py", "reconcile_release_evidence.py", "release_review_receipt.py", "customer_pilot_acceptance.py"):
        assert "customer_execution_scope_hash" in (root / "scripts" / name).read_text(encoding="utf-8")


def test_execution_templates_declare_required_checks():
    root = Path(__file__).resolve().parents[1]
    receipt = (root / "docs" / "evidence-templates" / "customer-execution-receipt-v1.json").read_text(encoding="utf-8")
    chain = (root / "docs" / "evidence-templates" / "customer-execution-chain-v1.json").read_text(encoding="utf-8")
    assert '"required_checks"' in receipt
    assert chain.count('"required_checks"') >= 3


def test_dual_tenant_rehearsal_verifier_is_present():
    root = Path(__file__).resolve().parents[1]
    verifier = (root / "scripts" / "verify_customer_rehearsal.py").read_text(encoding="utf-8")
    assert "customer-production-rehearsal-verification-v1" in verifier
    assert "跨租户重复" in verifier
    assert "require_trusted_signature" in verifier
    runbook = (root / "docs" / "customer-pilot-release-runbook.md").read_text(encoding="utf-8")
    assert "scripts.verify_customer_rehearsal" in runbook
    assert "--tenant-chain" in runbook
    template = root / "docs" / "evidence-templates" / "customer-production-rehearsal-verification-v1.json"
    assert "customer-production-rehearsal-verification-v1" in template.read_text(encoding="utf-8")
