"""Seed local development tenants, memberships, and API clients."""
from __future__ import annotations

from backend.database import SessionLocal, validate_development_seed_configuration
from backend.tenant_registry import seed_development_tenant_registry


def main() -> None:
    validate_development_seed_configuration()
    with SessionLocal() as session:
        seed_development_tenant_registry(session)
    print("Development tenant registry seeded.")


if __name__ == "__main__":
    main()
