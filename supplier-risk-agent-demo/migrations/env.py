from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from backend.database import Base
from backend import db_models  # noqa: F401


config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

database_url = os.getenv("DATABASE_URL")
if database_url:
    # ConfigParser interpolation must preserve percent-encoded URL bytes.
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(config.get_section(config.config_ini_section, {}), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        work_function = context.get_context().opts["fn"]

        def checked_migration_plan(revisions, migration_context):
            steps = list(work_function(revisions, migration_context))
            # Check the entire downgrade path before SQLite can apply nontransactional DDL.
            for step in steps:
                if getattr(step, "is_upgrade", True):
                    continue
                module = getattr(getattr(step, "revision", None), "module", None)
                preflight = getattr(module, "downgrade_preflight", None)
                if preflight:
                    preflight(connection)
            return steps

        context.configure(connection=connection, target_metadata=target_metadata, fn=checked_migration_plan)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
