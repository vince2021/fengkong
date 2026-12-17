from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_URL = f"sqlite:///{BASE_DIR / 'data' / 'platform.db'}"
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
AUTO_CREATE_SCHEMA = os.getenv("AUTO_CREATE_SCHEMA", "false").strip().lower()


class Base(DeclarativeBase):
    pass


engine_options = {"pool_pre_ping": True}
if DATABASE_URL.startswith("sqlite"):
    engine_options["connect_args"] = {"check_same_thread": False}
    engine_options["poolclass"] = NullPool

engine = create_engine(DATABASE_URL, **engine_options)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def validate_database_configuration(auto_create_schema: str = AUTO_CREATE_SCHEMA) -> None:
    if auto_create_schema != "false":
        raise RuntimeError("AUTO_CREATE_SCHEMA 必须为 false；请通过 Alembic 迁移管理数据库结构")


def validate_development_seed_configuration() -> None:
    if os.getenv("APP_ENV", "production").strip().lower() != "development":
        raise RuntimeError("演示种子命令仅允许在 APP_ENV=development 下运行")
    target = os.getenv("DATABASE_URL", "").strip()
    if not target:
        raise RuntimeError("演示种子命令必须显式指定隔离 DATABASE_URL")
    url = make_url(target)
    if url.get_backend_name() == "sqlite" and str(url.query.get("uri", "false")).lower() != "false":
        raise RuntimeError("演示种子命令不接受 SQLite URI 目标，请指定隔离数据库文件路径")
    if url.get_backend_name() == "sqlite" and url.database not in {None, "", ":memory:"}:
        if Path(url.database).resolve() == (BASE_DIR / "data" / "platform.db").resolve():
            raise RuntimeError("演示种子命令禁止写入默认 data/platform.db，请使用隔离数据库")
    validate_database_configuration()


def get_db_session() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
