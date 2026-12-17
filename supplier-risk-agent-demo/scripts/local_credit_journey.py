"""Run the synthetic credit journey on a fresh, owned PostgreSQL and browser stack."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys

from scripts.local_postgres_acceptance import (
    ROLE, PROJECT_ROOT, LocalAcceptanceError, _checked, _command, _database_url,
    _prepare, _private_file, _write_json,
)
from scripts.oidc_browser_rehearsal import managed_process, reserve_socket, wait_for

SCOPE = "local-postgres-synthetic-browser"


def run(output: Path, pg_bin: Path, node: Path, browser: Path | None):
    vite = PROJECT_ROOT / "frontend/node_modules/vite/bin/vite.js"
    if not (node.is_absolute() and node.is_file() and os.access(node, os.X_OK) and vite.is_file()):
        raise ValueError("frontend_dependencies_unavailable")
    if browser and not (browser.is_absolute() and browser.is_file() and os.access(browser, os.X_OK)):
        raise ValueError("browser_executable_unavailable")
    port = 55432  # Each run owns its socket directory; PostgreSQL never binds TCP.
    root, pg = _prepare(output, pg_bin, port)
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH")
           if key in os.environ}
    env.update(LC_ALL="C", APP_ENV="development", AUTH_MODE="dev", AUTO_CREATE_SCHEMA="false", STORAGE_BACKEND="local",
               LOCAL_STORAGE_PATH=str(root / "uploads"), DATABASE_URL=_database_url(root, "platform_local", port))
    if browser:
        env["TEST_BROWSER"] = str(browser)
    cluster, socket_dir = root / "cluster", root / "socket"
    socket_dir.mkdir(mode=0o700)
    summary = {"status": "failed", "evidence_scope": SCOPE, "customer_evidence": False,
               "release_authorized": False, "cluster_stopped": True}
    attempted, phase = False, "postgres"
    with _private_file(root / "execution.log", "wb") as log:
        def checked(*args, code, timeout=120, capture=False, environment=env):
            return _checked(list(map(str, args)), env=environment, log=log, code=code, timeout=timeout, capture=capture)

        def ctl(*args, **kwargs):
            return _command([str(pg / "pg_ctl"), "-D", str(cluster), *args], env=env, log=log, **kwargs)

        try:
            checked(pg / "initdb", "-D", cluster, "-U", ROLE, "--auth-local=trust", "--auth-host=reject",
                    "--encoding=UTF8", "--locale=C", code="postgres_init_failed")
            attempted = True
            summary["cluster_stopped"] = False
            checked(pg / "pg_ctl", "-D", cluster, "-l", root / "postgres.log",
                    "-o", f"-k {shlex.quote(str(socket_dir))} -p {port} -h ''", "-w", "-t", "30", "start",
                    code="postgres_start_failed", timeout=45)
            pg_client = ("-h", socket_dir, "-p", port, "-U", ROLE, "-w")
            probe = checked(pg / "psql", *pg_client, "-d", "postgres", "-XAt", "-c",
                            "SELECT current_setting('data_directory'), current_setting('listen_addresses'), current_user",
                            code="postgres_identity_probe_failed", capture=True)
            if probe.stdout.decode().rstrip("\n") != f"{cluster}||{ROLE}":
                raise LocalAcceptanceError("postgres_identity_mismatch")
            checked(pg / "createdb", *pg_client, "platform_local", code="postgres_create_failed")
            phase = "migration"
            checked(sys.executable, "-m", "alembic", "upgrade", "head", code="postgres_migration_failed")
            phase = "fixture"
            checked(sys.executable, "-m", "scripts.prepare_local_credit_journey", "--private-root", root,
                    code="fixture_preparation_failed")
            phase = "services"
            with ExitStack() as stack:
                api_socket = stack.enter_context(reserve_socket())
                api_url = f"http://127.0.0.1:{api_socket.getsockname()[1]}"
                api = stack.enter_context(managed_process(
                    [sys.executable, "-m", "uvicorn", "backend.main:app", "--fd", str(api_socket.fileno()), "--no-access-log"],
                    env=env, log=log, pass_fds=(api_socket.fileno(),)))
                wait_for(api_url + "/api/v1/health", api)
                with reserve_socket() as web_socket:
                    web_port = web_socket.getsockname()[1]
                web_url = f"http://127.0.0.1:{web_port}/"
                web = stack.enter_context(managed_process(
                    [str(node), str(vite), str(PROJECT_ROOT / "frontend"), "--host", "127.0.0.1",
                     "--port", str(web_port), "--strictPort", "--mode", "credit-journey"],
                    env={**env, "VITE_AUTH_MODE": "dev", "VITE_API_BASE_URL": "/api/v1", "VITE_API_PROXY_TARGET": api_url},
                    log=log))
                wait_for(web_url + "api/v1/health", web)
                phase = "browser"
                result = _command([str(node), "scripts/smoke_local_credit_journey.cjs"], log=log, timeout=240, capture=True,
                                  env={**env, "CONFIRM_LOCAL_CREDIT_JOURNEY": "1", "LOCAL_SMOKE_URL": web_url,
                                       "LOCAL_CREDIT_JOURNEY_FIXTURE": str(root / "fixture.json")})
                if result.returncode:
                    raise LocalAcceptanceError("browser_journey_failed")
                journey = json.loads(result.stdout)
                if journey.get("status") != "passed" or journey.get("evidence_scope") != SCOPE or journey.get("release_authorized") is not False:
                    raise LocalAcceptanceError("browser_summary_invalid")
                _write_json(root / "browser.json", journey)
            summary["status"] = "passed"
        except (OSError, RuntimeError, ValueError, LocalAcceptanceError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
            summary.update(phase=phase, reason_code=str(exc) if isinstance(exc, LocalAcceptanceError) else "local_journey_failed")
        finally:
            if attempted:
                try:
                    if ctl("status").returncode == 0:
                        ctl("-w", "-t", "30", "stop", "-m", "fast", timeout=45)
                    summary["cluster_stopped"] = ctl("status").returncode == 3
                except (OSError, subprocess.SubprocessError):
                    pass
                if not summary["cluster_stopped"]:
                    summary.update(status="failed", phase="cleanup", reason_code="postgres_shutdown_unconfirmed")
    _write_json(root / "summary.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--pg-bin", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--browser-executable", type=Path)
    args = parser.parse_args()
    previous = signal.signal(signal.SIGTERM, lambda *_: signal.raise_signal(signal.SIGINT))
    try:
        result = run(args.output_dir, args.pg_bin, args.node, args.browser_executable)
    except (ValueError, OSError, KeyboardInterrupt):
        result = {"status": "failed", "phase": "preflight", "evidence_scope": SCOPE,
                  "customer_evidence": False, "release_authorized": False}
    finally:
        signal.signal(signal.SIGTERM, previous)
    print(json.dumps(result))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
