from __future__ import annotations

import importlib
from copy import deepcopy
import unittest

from sqlalchemy import create_engine, text

from backend.decision_input_policy import (
    DEFAULT_POLICY, decision_input_policy_hash, effective_decision_input_policy,
    normalize_decision_input_policy,
)
from backend.repository import content_hash


class DecisionInputPolicyTest(unittest.TestCase):
    def test_default_policy_hash_matches_evidence_hash_and_modes_only_tighten(self) -> None:
        self.assertEqual(decision_input_policy_hash(DEFAULT_POLICY), content_hash(DEFAULT_POLICY))
        for platform in ("observe", "required"):
            for caller in (False, True):
                with self.subTest(platform=platform, caller=caller):
                    policy = {**deepcopy(DEFAULT_POLICY), "default_mode": platform}
                    effective = effective_decision_input_policy("tenant", "enterprise_rating", caller, policy)
                    self.assertEqual(effective["effective_mode"], "required" if platform == "required" or caller else "observe")
                    self.assertFalse(effective["caller_can_relax"])

    def test_invalid_policy_and_tampered_hash_are_rejected(self) -> None:
        for policy in ({"default_mode": "disabled"}, {"schema_version": "unknown"}, {"scenario_modes": {"typo": "required"}}, {"scenario_modes": {"credit_limit": "skip"}}):
            with self.subTest(policy=policy), self.assertRaises(ValueError):
                normalize_decision_input_policy(policy)
        with self.assertRaises(ValueError):
            effective_decision_input_policy("tenant", "credit_limit", False, DEFAULT_POLICY, stored_hash="")

    def test_lossy_downgrade_is_refused_before_schema_changes(self) -> None:
        module = importlib.import_module("migrations.versions.20261010_0121_decision_input_quality_policy")
        engine = create_engine("sqlite://")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE tenants (decision_input_policy_version INTEGER, decision_input_policy_hash TEXT)"))
                connection.execute(text("INSERT INTO tenants VALUES (1, :hash)"), {"hash": decision_input_policy_hash(DEFAULT_POLICY)})
                module.downgrade_preflight(connection)
                connection.execute(text("UPDATE tenants SET decision_input_policy_version = 2"))
                with self.assertRaisesRegex(RuntimeError, "governed decision"):
                    module.downgrade_preflight(connection)
        finally:
            engine.dispose()
