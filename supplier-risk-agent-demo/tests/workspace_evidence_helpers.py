"""Synthetic workspace projections for gate tests; never customer evidence."""
from datetime import datetime, timezone


def passing_workspace_check(*, observed_at=None, generated_at=None):
    observed_at = observed_at or datetime.now(timezone.utc)
    generated_at = generated_at or observed_at
    return {
        "key": "workspace_smoke", "status": "passed", "passed": True,
        "pilot_required": True, "production_required": False,
        "observed": {"observed_at": observed_at.isoformat()},
        "provenance": {"source": "synthetic-test", "commit_sha": "a" * 40,
                       "generated_at": generated_at.isoformat()},
    }
