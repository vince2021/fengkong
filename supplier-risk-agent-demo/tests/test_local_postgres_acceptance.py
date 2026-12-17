"""Lifecycle failures use fake commands; the fixed suite is separately run on PG."""
import hashlib
import json
import os
from pathlib import Path
import shlex
from types import SimpleNamespace

import pytest

from scripts import local_postgres_acceptance as cli
from scripts.evidence_envelope import canonical_json
from tests.test_postgres_business_evidence import passing_payload


def setup_fake(tmp_path, monkeypatch, *, failure=None):
    root = tmp_path / 'owned run $(never-execute)'
    root.mkdir(mode=0o700)
    binaries = tmp_path / 'bin'; calls = []; state = {'running': False, 'identity': False}
    monkeypatch.setattr(cli, '_prepare', lambda *args: (root, binaries))
    def command(argv, **kwargs):
        calls.append(argv)
        if Path(argv[0]).name == 'initdb': stage = 'init'
        elif Path(argv[0]).name == 'pg_ctl':
            if argv[-1] == 'start': stage = 'start'; state['running'] = True
            elif argv[-1] == 'status':
                return SimpleNamespace(returncode=0 if state['running'] else 3, stdout=b'')
            else:
                if failure != 'stop': state['running'] = False
                return SimpleNamespace(returncode=1 if failure == 'stop' else 0, stdout=b'')
        elif Path(argv[0]).name == 'psql':
            stage = 'identity'; state['identity'] = True
            identity = {'directory': str(root/'cluster'), 'listen': '', 'role': cli.ROLE, 'port': '55432'}
            if failure == 'identity_mismatch': identity['directory'] = '/another-server'
            return SimpleNamespace(returncode=0, stdout=json.dumps(identity).encode())
        elif Path(argv[0]).name == 'createdb':
            assert state['identity']; stage = 'create'
        elif 'alembic' in argv: stage = 'migrate'
        elif 'scripts.postgres_business_evidence' in argv:
            stage = 'regression'
            if failure == 'interrupt': raise KeyboardInterrupt
            raw = root/'postgres-business-execution.json'
            evidence = passing_payload()
            for key in ('source_before', 'source_after'):
                evidence['execution_context'][key]['tracked_inputs_clean'] = False
            raw.write_text(json.dumps(evidence))
        elif 'scripts.check_schema' in argv:
            stage = 'schema'
            if failure == stage: return SimpleNamespace(returncode=1, stdout=b'{"passed": false}')
            return SimpleNamespace(returncode=0, stdout=b'{"passed": true, "difference_count": 0}')
        else: raise AssertionError(argv)
        if failure == stage: return SimpleNamespace(returncode=1, stdout=b'')
        return SimpleNamespace(returncode=0, stdout=b'')
    monkeypatch.setattr(cli, '_command', command)
    return root, calls, state


def test_success_reuses_fixed_commands_and_closes_owned_cluster(tmp_path, monkeypatch):
    root, calls, state = setup_fake(tmp_path, monkeypatch)
    result = cli.run_local_acceptance(root, tmp_path/'bin')
    assert result['status'] == 'passed' and result['cluster_stopped'] is True
    assert result['customer_evidence'] is False and result['release_authorized'] is False
    assert result['release_context_error'] == 'postgres_execution_source_not_clean'
    assert not state['running']
    assert len([argv for argv in calls if Path(argv[0]).name == 'createdb']) == 3
    assert len([argv for argv in calls if 'scripts.check_schema' in argv]) == 3
    runner = next(argv for argv in calls if 'scripts.postgres_business_evidence' in argv)
    assert runner[-2:] == ['--output', str(root/'postgres-business-execution.json')]
    start = next(argv for argv in calls if argv[-1] == 'start')
    options = shlex.split(start[start.index('-o')+1])
    assert options == ['-k', str(root/'socket'), '-p', '55432', '-h', '']
    saved = json.loads((root/'summary.json').read_text())
    assert saved == result
    assert saved['report_hash'] == hashlib.sha256(canonical_json({k:v for k,v in saved.items() if k != 'report_hash'}).encode()).hexdigest()
    assert saved['execution_sha256'] == hashlib.sha256((root/'postgres-business-execution.json').read_bytes()).hexdigest()
    assert (root/'summary.json').stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('failure,code', [
    ('init','local_pg_init_failed'), ('start','local_pg_start_failed'),
    ('identity_mismatch','local_pg_identity_mismatch'), ('create','local_pg_database_create_failed'),
    ('migrate','local_pg_migration_failed'), ('regression','local_pg_regression_failed'),
    ('schema','local_pg_schema_failed'), ('interrupt','local_pg_interrupted'),
    ('stop','local_pg_shutdown_unconfirmed'),
])
def test_each_failure_keeps_diagnostics_and_stops_only_owned_cluster(tmp_path, monkeypatch, failure, code):
    root, calls, state = setup_fake(tmp_path, monkeypatch, failure=failure)
    result = cli.run_local_acceptance(root, tmp_path/'bin')
    assert result['status'] == 'failed' and code in result['failures']
    assert result['customer_evidence'] is False and result['release_authorized'] is False
    assert (root/'summary.json').exists() and (root/'execution.log').exists()
    if failure != 'stop': assert result['cluster_stopped'] is True and not state['running']
    else: assert result['cluster_stopped'] is False
    if failure == 'identity_mismatch': assert not any(Path(argv[0]).name == 'createdb' for argv in calls)
    if failure == 'init': assert not any(Path(argv[0]).name == 'pg_ctl' for argv in calls)
    if failure in {'regression','schema','stop'}: assert (root/'postgres-business-execution.json').exists()
    assert all(str(root/'cluster') in argv for argv in calls if Path(argv[0]).name == 'pg_ctl')


@pytest.mark.parametrize('symlink', [False, True])
def test_existing_output_is_rejected_before_any_command(tmp_path, monkeypatch, capsys, symlink):
    previous = tmp_path/'previous'; previous.mkdir(); (previous/'evidence').write_text('unchanged')
    output = tmp_path/'output'
    if symlink: output.symlink_to(previous, target_is_directory=True)
    else: output.mkdir()
    monkeypatch.setattr(cli, '_command', lambda *args, **kwargs: pytest.fail('no command permitted'))
    assert cli.main(['--output-dir', str(output), '--bin-dir', '/missing']) == 2
    assert json.loads(capsys.readouterr().out)['failure_code'] == 'local_pg_configuration_invalid'
    assert (previous/'evidence').read_text() == 'unchanged'


def test_inherited_database_and_libpq_targets_are_replaced(tmp_path, monkeypatch):
    for key in ['PGSERVICE','PGSERVICEFILE','PGHOST','PGHOSTADDR','PGDATABASE','PGOPTIONS','PGPASSWORD','DATABASE_URL','POSTGRES_RESTORE_DATABASE_URL','POSTGRES_MIGRATION_DATABASE_URL','PYTEST_ADDOPTS','PYTEST_PLUGINS','POSTGRES_TEST_CONTAINER']:
        monkeypatch.setenv(key, 'private-external-target')
    env = cli._environment(tmp_path, tmp_path/'bin', 55432)
    assert not any(key.startswith('PG') for key in env)
    for key in ['DATABASE_URL','POSTGRES_RESTORE_DATABASE_URL','POSTGRES_MIGRATION_DATABASE_URL']:
        assert 'private-external-target' not in env[key] and 'host=' in env[key]
    assert env['AUTH_MODE'] == 'dev' and env['AUTO_CREATE_SCHEMA'] == 'false'
    assert env['LOCAL_STORAGE_PATH'] == str(tmp_path/'objects')
    assert 'PYTEST_ADDOPTS' not in env and 'PYTEST_PLUGINS' not in env
    assert 'POSTGRES_TEST_CONTAINER' not in env


@pytest.mark.parametrize('failure', ['timeout', 'invalid_evidence'])
def test_exception_or_invalid_evidence_retains_attempt_and_closes_cluster(tmp_path, monkeypatch, failure):
    import subprocess
    root, calls, state = setup_fake(tmp_path, monkeypatch)
    original = cli._command
    def command(argv, **kwargs):
        if 'scripts.postgres_business_evidence' in argv:
            if failure == 'timeout': raise subprocess.TimeoutExpired(argv, 1)
            (root/'postgres-business-execution.json').write_text('{"passed": true}')
            return SimpleNamespace(returncode=0)
        return original(argv, **kwargs)
    monkeypatch.setattr(cli, '_command', command)
    result = cli.run_local_acceptance(root, tmp_path/'bin')
    assert result['status'] == 'failed' and result['cluster_stopped'] is True
    assert not state['running'] and (root/'summary.json').exists()
    if failure == 'invalid_evidence':
        assert (root/'postgres-business-execution.json').read_text() == '{"passed": true}'
        assert result['failures'] == ['local_pg_execution_evidence_invalid']


def test_configuration_validation_has_no_cluster_side_effects(monkeypatch):
    import tempfile
    with tempfile.TemporaryDirectory(prefix='pg-check-', dir='/private/tmp') as parent:
        base = Path(parent); binaries = base/'bin'; binaries.mkdir()
        for name in cli.BINARIES:
            file = binaries/name; file.write_text('unused'); file.chmod(0o700)
        output = base/'new'
        with pytest.raises(ValueError): cli._prepare(Path('relative'), binaries, 55432)
        with pytest.raises(ValueError): cli._prepare(output, binaries, 0)
        with pytest.raises(ValueError): cli._prepare(base/('x'*110), binaries, 55432)
        with pytest.raises(ValueError): cli._prepare(cli.PROJECT_ROOT/'forbidden-run-output', binaries, 55432)
        assert not output.exists() and not (cli.PROJECT_ROOT/'forbidden-run-output').exists()
        root, actual_bin = cli._prepare(output, binaries, 55432)
        assert root == output and actual_bin == binaries
        assert root.stat().st_mode & 0o777 == 0o700
        with pytest.raises(ValueError): cli._prepare(output, binaries, 55432)


def test_missing_binaries_does_not_create_output():
    import tempfile
    with tempfile.TemporaryDirectory(prefix='pg-check-', dir='/private/tmp') as parent:
        base = Path(parent); binaries = base/'bin'; binaries.mkdir(); output = base/'new'
        with pytest.raises(ValueError): cli._prepare(output, binaries, 55432)
        assert not output.exists()


def test_sigterm_during_cli_execution_runs_cleanup_and_restores_handler(tmp_path, monkeypatch, capsys):
    import signal
    root, calls, state = setup_fake(tmp_path, monkeypatch)
    original = cli._command
    def command(argv, **kwargs):
        if 'scripts.postgres_business_evidence' in argv:
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        return original(argv, **kwargs)
    monkeypatch.setattr(cli, '_command', command)
    previous = signal.getsignal(signal.SIGTERM)
    assert cli.main(['--output-dir', str(root), '--bin-dir', str(tmp_path/'bin')]) == 1
    assert signal.getsignal(signal.SIGTERM) == previous
    assert json.loads(capsys.readouterr().out)['cluster_stopped'] is True
    assert not state['running']
    assert json.loads((root/'summary.json').read_text())['failures'] == ['local_pg_interrupted']


def test_command_timeout_terminates_child_process_group(tmp_path):
    import subprocess
    import sys
    child_file = tmp_path/'child.pid'
    program = "import subprocess,sys,time;from pathlib import Path;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);Path(sys.argv[1]).write_text(str(p.pid));time.sleep(60)"
    with (tmp_path/'subprocess.log').open('wb') as log:
        with pytest.raises(subprocess.TimeoutExpired):
            cli._command([sys.executable, '-c', program, str(child_file)], env=os.environ.copy(), log=log, timeout=1)
    child = int(child_file.read_text())
    state = subprocess.run(['ps','-p',str(child),'-o','stat='],capture_output=True,text=True).stdout.strip()
    assert not state or state.startswith('Z'), 'owned grandchild still running after timeout'


@pytest.mark.parametrize("issue,expected", [
    (None, None),
    ("skipped", "local_pg_backup_report_invalid"),
    ("missing", "local_pg_backup_report_invalid"),
    ("pytest_failed", "local_pg_backup_regression_failed"),
])
def test_optional_real_backup_suite_cannot_turn_missing_or_skipped_runs_green(tmp_path, monkeypatch, issue, expected):
    import xml.etree.ElementTree as xml

    root, calls, state = setup_fake(tmp_path, monkeypatch)
    original = cli._command
    def command(argv, **kwargs):
        if 'pytest' not in argv:
            return original(argv, **kwargs)
        env = kwargs['env']
        assert env['RUN_POSTGRES_BACKUP_TESTS'] == '1'
        assert len({env[key] for key in ('DATABASE_URL', 'POSTGRES_BACKUP_RESTORE_DATABASE_URL',
                                       'POSTGRES_BACKUP_FUNCTION_DATABASE_URL')}) == 3
        assert all('external-run-target' not in value for value in env.values())
        if issue == "pytest_failed":
            return SimpleNamespace(returncode=1)
        if issue != "missing":
            suite = xml.Element('testsuite')
            for name in sorted(cli.BACKUP_CASES) + [f'case{i}' for i in range(6)]:
                element = xml.SubElement(suite, 'testcase', name=name)
                if issue == "skipped" and name == "case0":
                    xml.SubElement(element, 'skipped')
            xml.ElementTree(suite).write(root / 'backup-junit.xml')
        return SimpleNamespace(returncode=0)
    monkeypatch.setenv('POSTGRES_BACKUP_RESTORE_DATABASE_URL', 'external-run-target')
    monkeypatch.setenv('POSTGRES_BACKUP_FUNCTION_DATABASE_URL', 'external-run-target')
    monkeypatch.setattr(cli, '_command', command)
    result = cli.run_local_acceptance(root, tmp_path / 'bin', include_backup=True)
    assert result['cluster_stopped'] and not state['running']
    assert not result['customer_evidence'] and not result['release_authorized']
    assert len([argv for argv in calls if Path(argv[0]).name == 'createdb']) == 6
    if expected:
        assert result['status'] == result['backup']['status'] == 'failed'
        assert result['failures'] == [expected]
    else:
        assert result['status'] == result['backup']['status'] == 'passed'
        assert result['backup']['cases'] == 9
        assert result['backup']['junit_sha256'] == hashlib.sha256((root / 'backup-junit.xml').read_bytes()).hexdigest()
