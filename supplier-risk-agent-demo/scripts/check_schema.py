"""Read-only migration-head and ORM schema gate; never upgrade or stamp."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote
import warnings

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import SAWarning
from sqlalchemy.pool import NullPool

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _describe_difference(diff: tuple) -> dict:
    operation = diff[0]
    if operation.startswith("modify_"):
        return {"operation": operation, "table": diff[2], "column": diff[3],
                "before": str(diff[-2]), "after": str(diff[-1])}
    item = diff[1]
    result = {"operation": operation, "table": getattr(getattr(item, "table", None), "name", None),
              "name": getattr(item, "name", None)}
    if hasattr(item, "columns"):
        result["columns"] = [column.name for column in item.columns]
    if hasattr(item, "unique"):
        result["unique"] = bool(item.unique)
    if operation.endswith("_table"):
        result["table"] = item.name
    if operation.endswith("_column"):
        result.update(table=diff[2], name=diff[3].name)
    if operation.endswith("_fk"):
        result["targets"] = [element.target_fullname for element in item.elements]
        result["ondelete"] = item.ondelete
    return result


def inspect_schema(connection: Connection) -> dict:
    from backend import db_models  # noqa: F401
    from backend.database import Base

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    expected = sorted(ScriptDirectory.from_config(config).get_heads())
    context = MigrationContext.configure(connection, opts={"compare_type": True})
    current = sorted(context.get_current_heads())
    differences = []
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="Cannot correctly sort tables.*", category=SAWarning)
        raw_differences = compare_metadata(context, Base.metadata)
    for difference in raw_differences:
        items = difference if isinstance(difference, list) else [difference]
        differences.extend(_describe_difference(item) for item in items)
    return {
        "schema_version": "database-schema-gate-v1",
        "dialect": connection.dialect.name,
        "read_only": True,
        "expected_heads": expected,
        "current_heads": current,
        "single_head": len(expected) == 1,
        "at_head": current == expected,
        "difference_count": len(differences),
        "differences": differences,
        "passed": len(expected) == 1 and current == expected and not differences,
    }


def check_database(database_url: str) -> dict:
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        if url.query or url.database in (None, "", ":memory:") or url.database.startswith("file:"):
            raise ValueError("Specify an existing SQLite file, not an in-memory database or URI")
        path = Path(url.database).resolve(strict=True)
        if not path.is_file():
            raise ValueError("SQLite target must be an existing file")
        url = url.set(database=f"file:{quote(str(path), safe='/')}", query={"mode": "ro", "uri": "true"})
    elif url.get_backend_name() != "postgresql":
        raise ValueError("Only SQLite and PostgreSQL are supported by this schema gate")
    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as connection, connection.begin():
            if connection.dialect.name == "postgresql":
                connection.execute(text("SET TRANSACTION READ ONLY"))
            return inspect_schema(connection)
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="只读核验迁移版本与 ORM 结构，不执行升级或 stamp")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"), help="显式数据库 URL；也可使用 DATABASE_URL")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("必须显式提供 --database-url 或 DATABASE_URL；不会回退到默认业务库")
    try:
        report = check_database(args.database_url)
    except Exception as exc:
        # Do not print connection URLs, driver errors or credentials.
        print(json.dumps({"schema_version": "database-schema-gate-v1", "passed": False,
                          "error_type": type(exc).__name__, "error": "Schema inspection failed; check target and connectivity"}))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
