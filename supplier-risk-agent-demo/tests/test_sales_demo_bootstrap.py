from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_KEYS = ("APP_ENV", "AUTH_MODE", "DATABASE_URL", "AUTO_CREATE_SCHEMA", "STORAGE_BACKEND", "LOCAL_STORAGE_PATH")


class SalesDemoBootstrapTest(unittest.TestCase):
    def _run(
        self,
        target: Path,
        *,
        confirmed: bool = True,
        config: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        environment = {key: value for key, value in os.environ.items() if key not in CONFIG_KEYS}
        arguments = [
            sys.executable,
            "-m",
            "scripts.bootstrap_sales_demo",
            "--database-path",
            str(target),
        ]
        if confirmed:
            arguments.append("--confirm-development-demo")
        return subprocess.run(
            arguments,
            cwd=PROJECT_ROOT,
            env={**environment, **(config or {})},
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )

    def test_requires_explicit_development_confirmation_without_creating_database(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "demo.db"
            result = self._run(target, confirmed=False)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--confirm-development-demo", result.stderr)
            self.assertFalse(target.exists())

    def test_refuses_conflicting_production_environment_without_creating_database(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "demo.db"
            result = self._run(target, config={"APP_ENV": "production"})

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("APP_ENV", result.stderr)
            self.assertFalse(target.exists())

    def test_refuses_external_attachment_backend_without_creating_database(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "demo.db"
            result = self._run(target, config={"STORAGE_BACKEND": "s3"})

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("独立的本机附件目录", result.stderr)
            self.assertFalse(target.exists())

    def test_bootstrap_is_repeatable_and_verifies_the_full_golden_path(self) -> None:
        with TemporaryDirectory() as directory:
            target = Path(directory) / "demo.db"
            first = self._run(target)
            second = self._run(target)

            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            first_body = json.loads(first.stdout)
            second_body = json.loads(second.stdout)
            self.assertEqual(first_body["status"], "passed")
            self.assertEqual(first_body["target"], "isolated_development_demo")
            approval = first_body["tenant_api"]["approval_demo"]
            scorecard = first_body["tenant_api"]["scorecard_demo"]
            self.assertEqual(scorecard, second_body["tenant_api"]["scorecard_demo"])
            self.assertEqual(scorecard["scope"], "local-synthetic-sales-demo")
            self.assertEqual((scorecard["code"], scorecard["version"]), ("DEMO-SUPPLIER-SCORECARD", 1))
            self.assertNotEqual(scorecard["maker"], scorecard["reviewer"])
            self.assertEqual(scorecard["examples"]["stable"]["score"], 900)
            self.assertEqual(scorecard["examples"]["review"]["score"], 446.67)
            challenger = first_body["tenant_api"]["challenger_demo"]
            self.assertEqual(challenger, second_body["tenant_api"]["challenger_demo"])
            self.assertEqual(challenger["scope"], "local-synthetic-sales-demo")
            self.assertEqual((challenger["sample_count"], challenger["evidence_level"], challenger["gate_status"]),
                             (3, "unlabeled", "blocked"))
            self.assertEqual(challenger["candidate_status"], "draft")
            self.assertEqual(challenger["champion_version"], first_body["tenant_api"]["model"]["version"])
            changed = challenger["examples"]["cp_supplier_mid_001"]
            self.assertEqual((changed["champion"]["admission"], changed["challenger"]["admission"]), ("人工复核", "禁入"))
            self.assertEqual(changed["challenger"]["business_score"], 446.67)
            self.assertEqual([item["weight"] for item in changed["challenger"]["scorecard_bins"]], [45, 35, 20])
            self.assertEqual(changed["challenger"]["suggested_limit"], 0)
            self.assertEqual(changed["challenger"]["suggested_term_days"], 0)
            self.assertEqual(approval, second_body["tenant_api"]["approval_demo"])
            self.assertEqual(approval["evidence_scope"], "local-synthetic-sales-demo")
            self.assertTrue(approval["uses_replay_sample"] and approval["source_verified_by_approver"])
            self.assertEqual(approval["counterparty_id"], "cp_supplier_mid_001")
            source = first_body["tenant_api"]["decisions"]["review"]
            self.assertEqual(approval["source_request_id"], source["request_id"])
            self.assertEqual(approval["source_evidence_hash"], source["evidence_hash"])
            self.assertEqual(approval["source_model_version"], challenger["champion_version"])
            self.assertEqual(approval["source_final_admission"], "manual_review")
            self.assertEqual(approval["current_stage"], "final_strategy")
            self.assertGreater(approval["pending_signoffs"], 0)
            self.assertGreater(approval["suggested_limit"], 0)
            self.assertGreater(approval["suggested_term_days"], 0)
            self.assertFalse(approval["facility_created"])
            uploads = Path(first_body["local_storage_path"])
            self.assertEqual(uploads, target.resolve().with_name("demo.db.uploads"))
            with sqlite3.connect(target) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM rule_center_replay_comparison_runs").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM model_releases").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM approval_cases").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM credit_facilities").fetchone()[0], 0)
                records = db.execute("SELECT object_key, review_status FROM documents").fetchall()
                self.assertEqual(len(records), 3)
                self.assertTrue(all(status == "verified" and (uploads / key).is_file()
                                    for key, status in records))
            self.assertEqual(first_body["seeds"]["totals"], {
                "tenants": 3,
                "counterparties": 42,
                "published_active_indicators": 201,
                "draft_inactive_indicators": 32,
                "rules": 25,
                "rule_sets": 4,
                "pipelines": 3,
            })
            self.assertTrue(all(first_body["golden_path"]["checks"].values()))
            self.assertEqual(first_body["golden_path"]["fixed_case_count"], 42)
            self.assertEqual(first_body["golden_path"]["evidence_level"], "non_supervised")
            self.assertEqual(first_body["tenant_api"]["status"], "passed")
            self.assertEqual(first_body["tenant_api"]["tenant_id"], "tenant-demo-hengxin")
            self.assertEqual(first_body["tenant_api"]["client_id"], "erp-integration-sandbox")
            self.assertEqual(first_body["tenant_api"]["counterparty_count"], 14)
            self.assertEqual(first_body["tenant_api"]["runtime"]["status"], "ready")
            self.assertEqual(first_body["tenant_api"]["runtime"]["runtime"], {
                "environment": "development", "auth_mode": "dev",
            })
            self.assertTrue(first_body["tenant_api"]["runtime"]["database"]["at_head"])
            self.assertEqual(set(first_body["tenant_api"]["decisions"]), {"automatic", "review", "reject"})
            self.assertTrue(all(
                item["idempotent_replay_verified"]
                for item in first_body["tenant_api"]["decisions"].values()
            ))
            self.assertFalse(first_body["tenant_api"]["decisions"]["automatic"]["review_required"])
            self.assertTrue(first_body["tenant_api"]["decisions"]["review"]["review_required"])
            self.assertEqual(first_body["tenant_api"]["cross_tenant_read"]["status_code"], 404)
            self.assertEqual(
                first_body["tenant_api"]["cross_tenant_read"]["error_code"],
                "DECISION_NOT_FOUND",
            )
            self.assertEqual(
                first_body["golden_path"]["evidence_hash"],
                second_body["golden_path"]["evidence_hash"],
            )
            self.assertEqual(
                first_body["tenant_api"]["decisions"],
                second_body["tenant_api"]["decisions"],
            )
            self.assertEqual(second_body["seeds"]["created_counterparties"], 0)
            self.assertEqual(second_body["seeds"]["created_rule_assets"], {
                "rules": 0, "rule_sets": 0, "pipelines": 0,
            })


if __name__ == "__main__":
    unittest.main()
