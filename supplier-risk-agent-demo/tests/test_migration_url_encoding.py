"""Alembic ConfigParser must not interpret URL percent escapes as interpolation."""
import os
from pathlib import Path
import subprocess
import sys

from scripts.check_schema import check_database

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_sqlite_migrations_preserve_literal_percent_in_database_path(tmp_path):
    database = tmp_path/'migration%encoding.db'
    url = f'sqlite:///{database}'
    result = subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'],
        cwd=PROJECT_ROOT, env={**os.environ, 'DATABASE_URL': url, 'APP_ENV': 'development',
                               'AUTH_MODE': 'dev', 'AUTO_CREATE_SCHEMA': 'false'},
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert database.exists()
    assert check_database(url)['passed']


def test_offline_postgres_url_preserves_encoded_socket_and_credentials():
    url = 'postgresql+psycopg://synthetic:synthetic%40password%25@/synthetic?host=%2Ftmp%2Fsynthetic-socket'
    result = subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'base', '--sql'],
        cwd=PROJECT_ROOT, env={**os.environ, 'DATABASE_URL': url, 'APP_ENV': 'development',
                               'AUTH_MODE': 'dev', 'AUTO_CREATE_SCHEMA': 'false'},
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0
    assert 'invalid interpolation' not in result.stderr
    assert 'synthetic%40password' not in result.stderr + result.stdout
