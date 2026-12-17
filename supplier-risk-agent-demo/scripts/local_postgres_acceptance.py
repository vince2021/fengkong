"""Own an isolated local PostgreSQL lifecycle and reuse the fixed acceptance suite.

No existing cluster/URL is accepted. Retained output is local development
material, never customer acceptance or release authorization.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import shlex
import signal
from pathlib import Path
import subprocess
import sys
from urllib.parse import quote
from xml.etree import ElementTree

from scripts.evidence_envelope import canonical_json
from scripts.postgres_business_evidence import execution_error
from scripts.postgres_execution_context import release_context_error

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ROLE = 'platform_local_runner'
DATABASES = {kind: f'local_acceptance_{kind}' for kind in ('business', 'restore', 'migration')}
BACKUP_DATABASES = {kind: f'local_backup_{kind}' for kind in ('source', 'restore', 'guard')}
BACKUP_CASES = {
    'test_real_snapshot_dump_restore_objects_and_fixed_decision_replay',
    'test_same_configured_database_is_refused_without_connection',
    'test_same_physical_database_via_endpoint_alias_is_refused',
}
BINARIES = ('initdb', 'pg_ctl', 'postgres', 'createdb', 'psql', 'pg_dump', 'pg_restore')


class LocalAcceptanceError(Exception):
    """Only fixed, non-sensitive codes are allowed into the summary."""


def _private_file(path: Path, mode: str = 'w'):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    return os.fdopen(fd, mode)


def _write_json(path: Path, value: dict) -> None:
    with _private_file(path) as output:
        output.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def _database_url(root: Path, name: str, port: int) -> str:
    socket = quote(str(root / 'socket'), safe='')
    return f'postgresql+psycopg://{ROLE}@/{name}?host={socket}&port={port}'


def _environment(root: Path, binaries: Path, port: int) -> dict[str, str]:
    # libpq service files/options must not redirect the owned local commands.
    env = {key: value for key, value in os.environ.items() if not key.startswith('PG')}
    for key in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS', 'POSTGRES_TEST_CONTAINER'):
        env.pop(key, None)
    for key in ('RUN_POSTGRES_BACKUP_TESTS', 'POSTGRES_BACKUP_RESTORE_DATABASE_URL', 'POSTGRES_BACKUP_FUNCTION_DATABASE_URL'):
        env.pop(key, None)
    urls = {kind: _database_url(root, name, port) for kind, name in DATABASES.items()}
    env.update(APP_ENV='development', AUTH_MODE='dev', AUTO_CREATE_SCHEMA='false', RUN_POSTGRES_TESTS='1',
               STORAGE_BACKEND='local', LOCAL_STORAGE_PATH=str(root / 'objects'),
               DATABASE_URL=urls['business'], POSTGRES_RESTORE_DATABASE_URL=urls['restore'],
               POSTGRES_MIGRATION_DATABASE_URL=urls['migration'], POSTGRES_TEST_BIN=str(binaries))
    return env


def _command(argv: list[str], *, env: dict, log, timeout: int = 120, capture: bool = False):
    with subprocess.Popen(argv, cwd=PROJECT_ROOT, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE if capture else log, stderr=log,
                          start_new_session=True) as process:
        try:
            output, _ = process.communicate(timeout=timeout)
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            # Own a separate process group so probes spawned by pytest also stop.
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.communicate()
            raise
        return subprocess.CompletedProcess(argv, process.returncode, output)


def _checked(argv: list[str], *, env: dict, log, code: str, timeout: int = 120, capture: bool = False):
    result = _command(argv, env=env, log=log, timeout=timeout, capture=capture)
    if result.returncode:
        raise LocalAcceptanceError(code)
    return result


def _prepare(output_dir: Path, bin_dir: Path, port: int) -> tuple[Path, Path]:
    if not output_dir.is_absolute() or not bin_dir.is_absolute() or not 1 <= port <= 65535:
        raise ValueError('invalid_local_configuration')
    if output_dir.exists() or output_dir.is_symlink():
        raise ValueError('output_directory_already_exists')
    root = output_dir.parent.resolve(strict=True) / output_dir.name
    if root.is_relative_to(PROJECT_ROOT):
        raise ValueError('output_must_be_outside_source_tree')
    # PostgreSQL's Unix socket filename has a platform-dependent length limit.
    if len(os.fsencode(str(root / 'socket' / f'.s.PGSQL.{port}'))) >= 100:
        raise ValueError('socket_path_too_long')
    binaries = bin_dir.resolve(strict=True)
    if any(not (binaries / name).is_file() or not os.access(binaries / name, os.X_OK) for name in BINARIES):
        raise ValueError('postgres_binaries_unavailable')
    root.mkdir(mode=0o700)
    return root, binaries


def _backup_suite(root, binaries, port, client, env, log, result):
    for name in BACKUP_DATABASES.values():
        _checked([str(binaries / 'createdb'), *client, name], env=env, log=log, code='local_pg_backup_database_create_failed')
    urls = {kind: _database_url(root, name, port) for kind, name in BACKUP_DATABASES.items()}
    backup_env = {**env, 'DATABASE_URL': urls['source'], 'RUN_POSTGRES_BACKUP_TESTS': '1',
                  'POSTGRES_BACKUP_RESTORE_DATABASE_URL': urls['restore'],
                  'POSTGRES_BACKUP_FUNCTION_DATABASE_URL': urls['guard']}
    _checked([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=backup_env, log=log, code='local_pg_backup_migration_failed')
    junit = root / 'backup-junit.xml'
    _checked([sys.executable, '-m', 'pytest', '-q', 'tests/test_postgres_backup_adapter.py',
              f'--basetemp={root / "backup-tests"}', f'--junitxml={junit}'],
             env=backup_env, log=log, code='local_pg_backup_regression_failed', timeout=1200)
    try:
        raw = junit.read_bytes()
        suite = ElementTree.fromstring(raw)
        cases = list(suite.iter('testcase'))
        names = {case.get('name') for case in cases}
    except (OSError, ElementTree.ParseError):
        raise LocalAcceptanceError('local_pg_backup_report_invalid') from None
    if (len(cases) < 9 or len(names) != len(cases) or not BACKUP_CASES <= names
            or any(next(suite.iter(tag), None) is not None for tag in ('failure', 'error', 'skipped'))):
        raise LocalAcceptanceError('local_pg_backup_report_invalid')
    result['backup'].update(status='passed', cases=len(cases), junit_sha256=hashlib.sha256(raw).hexdigest())


def run_local_acceptance(output_dir: Path, bin_dir: Path, *, port: int = 55432, include_backup: bool = False) -> dict:
    root, binaries = _prepare(output_dir, bin_dir, port)
    started_at = datetime.now(timezone.utc).isoformat()
    env = _environment(root, binaries, port)
    cluster, socket = root / 'cluster', root / 'socket'
    socket.mkdir(mode=0o700)
    result = {'report_version': 'local-postgres-acceptance-v1', 'status': 'failed',
              'execution_scope': 'owned-local-postgresql', 'customer_evidence': False,
              'release_authorized': False, 'started_at': started_at,
              'databases': DATABASES.copy(), 'cluster_stopped': None, 'failures': []}
    if include_backup:
        result['backup'] = {'status': 'not_run', 'databases': BACKUP_DATABASES.copy()}
    start_attempted = False
    with _private_file(root / 'execution.log', 'wb') as log:
        try:
            _checked([str(binaries / 'initdb'), '-D', str(cluster), '-U', ROLE,
                      '--auth-local=trust', '--auth-host=reject', '--encoding=UTF8', '--locale=C'],
                     env=env, log=log, code='local_pg_init_failed')
            start_attempted = True  # A timed-out/failed pg_ctl can still start a server.
            _checked([str(binaries / 'pg_ctl'), '-D', str(cluster), '-l', str(root / 'postgres.log'),
                      '-o', f"-k {shlex.quote(str(socket))} -p {port} -h ''", '-w', '-t', '30', 'start'],
                     env=env, log=log, code='local_pg_start_failed', timeout=45)
            # Validate the actual server before any database creation or migration.
            query = "SELECT json_build_object('directory',current_setting('data_directory'),'listen',current_setting('listen_addresses'),'role',current_user,'port',current_setting('port'))"
            client = ['-h', str(socket), '-p', str(port), '-U', ROLE, '-w']
            probe = _checked([str(binaries / 'psql'), *client, '-d', 'postgres', '-XAt', '-c', query],
                             env=env, log=log, code='local_pg_identity_probe_failed', capture=True)
            identity = json.loads(probe.stdout)
            if identity != {'directory': str(cluster), 'listen': '', 'role': ROLE, 'port': str(port)}:
                raise LocalAcceptanceError('local_pg_identity_mismatch')
            result['server_identity_verified'] = True
            for name in DATABASES.values():
                _checked([str(binaries / 'createdb'), *client, name], env=env, log=log, code='local_pg_database_create_failed')
            _checked([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env, log=log, code='local_pg_migration_failed')
            raw = root / 'postgres-business-execution.json'
            _checked([sys.executable, '-m', 'scripts.postgres_business_evidence', '--output', str(raw)],
                     env=env, log=log, code='local_pg_regression_failed', timeout=1200)
            raw_bytes = raw.read_bytes()
            payload = json.loads(raw_bytes)
            error = execution_error(payload)
            if error:
                raise LocalAcceptanceError('local_pg_execution_evidence_invalid')
            result.update(summary=payload['summary'], execution_context=payload['execution_context'],
                          execution_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                          release_context_error=release_context_error(payload['execution_context'],
                              commit_sha=payload['execution_context']['source_after']['observed_commit_sha']))
            schemas = {}
            for kind in DATABASES:
                schema_env = {**env, 'DATABASE_URL': env[{'business': 'DATABASE_URL',
                    'restore': 'POSTGRES_RESTORE_DATABASE_URL', 'migration': 'POSTGRES_MIGRATION_DATABASE_URL'}[kind]]}
                check = _command([sys.executable, '-m', 'scripts.check_schema'], env=schema_env,
                                 log=log, capture=True)
                with _private_file(root / f'schema-{kind}.json', 'wb') as output:
                    output.write(check.stdout)
                schemas[kind] = json.loads(check.stdout)
                if check.returncode or schemas[kind].get('passed') is not True:
                    raise LocalAcceptanceError('local_pg_schema_failed')
            result['schemas'] = schemas
            if include_backup:
                result['backup']['status'] = 'failed'  # Remains failed unless the real suite passes.
                _backup_suite(root, binaries, port, client, env, log, result)
            result['status'] = 'passed'
        except LocalAcceptanceError as exc:
            result['failures'].append(str(exc))
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            result['failures'].append('local_pg_execution_failed')
        except KeyboardInterrupt:
            result['failures'].append('local_pg_interrupted')
        finally:
            if start_attempted:
                try:
                    status = _command([str(binaries / 'pg_ctl'), '-D', str(cluster), 'status'], env=env, log=log)
                    if status.returncode == 0:
                        _command([str(binaries / 'pg_ctl'), '-D', str(cluster), '-w', '-t', '30', 'stop', '-m', 'fast'],
                                 env=env, log=log, timeout=45)
                        status = _command([str(binaries / 'pg_ctl'), '-D', str(cluster), 'status'], env=env, log=log)
                    result['cluster_stopped'] = status.returncode == 3
                except (OSError, subprocess.SubprocessError):
                    result['cluster_stopped'] = False
                if not result['cluster_stopped']:
                    result['failures'].append('local_pg_shutdown_unconfirmed')
                    result['status'] = 'failed'
            else:
                result['cluster_stopped'] = True
    result['completed_at'] = datetime.now(timezone.utc).isoformat()
    result['report_hash'] = hashlib.sha256(canonical_json(result).encode()).hexdigest()
    _write_json(root / 'summary.json', result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='本机专属PostgreSQL集群完整验收，不接受已有数据库或集群')
    parser.add_argument('--output-dir', required=True, type=Path, help='尚不存在的绝对路径，保留集群、私有日志与原始结果')
    parser.add_argument('--bin-dir', required=True, type=Path, help='已安装PostgreSQL的bin绝对路径')
    parser.add_argument('--port', type=int, default=55432, help='仅Unix socket端口，不开放TCP')
    parser.add_argument('--include-backup', action='store_true', help='额外运行三库隔离的客户备份适配器本机演练')
    args = parser.parse_args(argv)
    def terminate(_signum, _frame):
        raise KeyboardInterrupt
    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        result = run_local_acceptance(args.output_dir, args.bin_dir, port=args.port, include_backup=args.include_backup)
    except (OSError, ValueError):
        print(json.dumps({'status': 'invalid', 'failure_code': 'local_pg_configuration_invalid',
                          'customer_evidence': False, 'release_authorized': False}))
        return 2
    finally:
        signal.signal(signal.SIGTERM, previous)
    print(json.dumps({'status': result['status'], 'failures': result['failures'],
                      'cluster_stopped': result['cluster_stopped'],
                      'customer_evidence': False, 'release_authorized': False}))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
