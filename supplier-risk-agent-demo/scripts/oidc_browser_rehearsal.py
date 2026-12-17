"""Opt-in local browser integration rehearsal; never customer release evidence.

Starts a synthetic loopback IdP, a migrated temporary SQLite API and real Vite
frontend. No customer URLs, credentials, database or application files are used.
Requires Node, Playwright and a browser already installed by the operator.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack, contextmanager
import hashlib
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import urlopen

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from scripts.intake_customer_evidence import INPUT_FILES, intake_customer_evidence

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ("success", "deny-refresh", "deny-logout", "wrong-tenant", "wrong-password", "invalid-api", "api-redirect")


class SyntheticIdP:
    """Small test fixture, deliberately not a deployable identity service."""

    def __init__(self, app_url: str, scenario: str = "success") -> None:
        self.app_url = app_url
        self.scenario = scenario
        self.issuer = ""
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.accounts = {
            "operator": {"subject": "risk-demo", "tenant_id": "tenant-demo-hengxin", "role": "risk_manager"},
            "limited": {"subject": "manager-demo", "tenant_id": "tenant-demo-hengxin", "role": "relationship_manager"},
            "other_tenant": {"subject": "risk-alt-browser", "tenant_id": "tenant-demo-alt", "role": "risk_manager"},
        }
        self.password = secrets.token_urlsafe(24)
        self.forms: dict = {}
        self.codes: dict = {}
        self.refresh: dict = {}
        self.counts = {key: 0 for key in ("authorizations", "logins", "pkce_exchanges", "refreshes", "logouts", "logout_denials")}
        self.lock = threading.Lock()

    def handler(self):
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass  # Never record authorization URLs, credentials or tokens.

            def reply(self, status, body=b"", content_type="application/json", location=None):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", fixture.app_url)
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def json(self, status, body):
                self.reply(status, json.dumps(body).encode())

            def do_OPTIONS(self):
                self.reply(204)

            def do_GET(self):
                with fixture.lock:
                    self.handle_get()

            def handle_get(self):
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query)
                one = lambda key: query.get(key, [""])[0]
                if parsed.path == "/.well-known/openid-configuration":
                    self.json(200, {"issuer": fixture.issuer,
                        "authorization_endpoint": fixture.issuer + "/authorize",
                        "token_endpoint": fixture.issuer + "/token", "jwks_uri": fixture.issuer + "/jwks",
                        "end_session_endpoint": fixture.issuer + "/logout",
                        "response_types_supported": ["code"], "subject_types_supported": ["public"],
                        "id_token_signing_alg_values_supported": ["RS256"],
                        "token_endpoint_auth_methods_supported": ["none"],
                        "code_challenge_methods_supported": ["S256"],
                        "grant_types_supported": ["authorization_code", "refresh_token"],
                        "scopes_supported": ["openid", "profile", "offline_access"]})
                elif parsed.path == "/jwks":
                    key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(fixture.key.public_key()))
                    key.update(kid="local-rehearsal", use="sig", alg="RS256")
                    self.json(200, {"keys": [key]})
                elif parsed.path == "/authorize":
                    fixture.counts["authorizations"] += 1
                    if not (one("client_id") == "platform-console" and one("response_type") == "code" and
                            one("redirect_uri") == fixture.app_url + "/auth/callback" and one("state") and
                            one("code_challenge") and one("code_challenge_method") == "S256"):
                        self.json(400, {"error": "invalid_request"})
                        return
                    ticket = secrets.token_urlsafe(24)
                    fixture.forms[ticket] = {"query": query, "deadline": time.monotonic() + 60}
                    body = ('<!doctype html><html><head><title>Local synthetic IdP</title></head><body>'
                        '<p>Local synthetic rehearsal only</p><form method="post" action="/login">'
                        f'<input type="hidden" name="ticket" value="{html.escape(ticket)}">'
                        '<label>Username<input name="username"></label><label>Password'
                        '<input name="password" type="password"></label>'
                        '<button type="submit">Sign in</button></form></body></html>')
                    self.reply(200, body.encode(), "text/html; charset=utf-8")
                elif parsed.path == "/logout":
                    try:
                        jwt.decode(one("id_token_hint"), fixture.key.public_key(), algorithms=["RS256"],
                                   issuer=fixture.issuer, audience="platform-console")
                    except jwt.PyJWTError:
                        self.json(400, {"error": "invalid_hint"})
                        return
                    if one("post_logout_redirect_uri") != fixture.app_url + "/auth/logout-callback":
                        self.json(400, {"error": "invalid_request"})
                        return
                    if fixture.scenario == "deny-logout":
                        fixture.counts["logout_denials"] += 1
                        self.json(503, {"error": "local_logout_denied"})
                        return
                    fixture.counts["logouts"] += 1
                    suffix = "?" + urlencode({"state": one("state")}) if one("state") else ""
                    self.reply(302, location=one("post_logout_redirect_uri") + suffix)
                else:
                    self.json(404, {"error": "not_found"})

            def do_POST(self):
                with fixture.lock:
                    self.handle_post()

            def handle_post(self):
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    self.json(400, {"error": "invalid_request"})
                    return
                body = parse_qs(self.rfile.read(length).decode())
                one = lambda key: body.get(key, [""])[0]
                if self.path == "/login":
                    form = fixture.forms.pop(one("ticket"), None)
                    if not form or form["deadline"] < time.monotonic() or one("username") not in fixture.accounts or not secrets.compare_digest(one("password"), fixture.password):
                        self.json(401, {"error": "access_denied"})
                        return
                    code = secrets.token_urlsafe(24)
                    fixture.codes[code] = {**form, "account": one("username")}
                    fixture.counts["logins"] += 1
                    query = form["query"]
                    self.reply(302, location=query["redirect_uri"][0] + "?" + urlencode({"code": code, "state": query["state"][0]}))
                elif self.path == "/token":
                    if one("client_id") != "platform-console":
                        self.json(400, {"error": "invalid_client"})
                        return
                    if one("grant_type") == "authorization_code":
                        grant = fixture.codes.pop(one("code"), None)
                        challenge = base64.urlsafe_b64encode(hashlib.sha256(one("code_verifier").encode()).digest()).decode().rstrip("=")
                        if not grant or grant["deadline"] < time.monotonic() or not one("code_verifier") or challenge != grant["query"]["code_challenge"][0] or one("redirect_uri") != fixture.app_url + "/auth/callback":
                            self.json(400, {"error": "invalid_grant"})
                            return
                        fixture.counts["pkce_exchanges"] += 1
                        self.json(200, fixture.tokens(grant["account"], grant["query"].get("nonce", [None])[0]))
                    elif one("grant_type") == "refresh_token":
                        original = fixture.refresh.pop(one("refresh_token"), None)
                        if not original or fixture.scenario == "deny-refresh":
                            self.json(400, {"error": "invalid_grant"})
                            return
                        fixture.counts["refreshes"] += 1
                        self.json(200, fixture.tokens(original["account"], auth_time=original["auth_time"]))
                    else:
                        self.json(400, {"error": "unsupported_grant_type"})
                else:
                    self.json(404, {"error": "not_found"})

        return Handler

    def tokens(self, name, nonce=None, auth_time=None):
        account = self.accounts[name]
        now = int(time.time())
        auth_time = now if auth_time is None else auth_time
        common = {"iss": self.issuer, "sub": account["subject"], "iat": now, "auth_time": auth_time}
        access = {**common, "aud": "risk-platform-api", "exp": now + 65, "jti": secrets.token_hex(16),
                  "client_id": "platform-console", "tenant_id": account["tenant_id"], "roles": [account["role"]]}
        if self.scenario == "wrong-tenant" and name == "operator":
            access["tenant_id"] = "tenant-demo-alt"
        identity = {**common, "aud": "platform-console", "exp": now + 1200}
        if nonce:
            identity["nonce"] = nonce
        refresh = secrets.token_urlsafe(32)
        self.refresh[refresh] = {"account": name, "auth_time": auth_time}
        encode = lambda value: jwt.encode(value, self.key, algorithm="RS256", headers={"kid": "local-rehearsal"})
        return {"access_token": encode(access), "id_token": encode(identity), "refresh_token": refresh,
                "token_type": "Bearer", "expires_in": 65, "scope": "openid profile offline_access"}


def reserve_socket():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


@contextmanager
def managed_process(argv, *, env, log, pass_fds=(), cwd=ROOT, stop_signal=signal.SIGTERM):
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=log, stderr=log,
                               start_new_session=True, pass_fds=pass_fds)
    try:
        yield process
    finally:
        if process.poll() is None:
            os.killpg(process.pid, stop_signal)
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=8)


def wait_for(url, process):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("local_service_exited")
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, URLError):
            pass
        time.sleep(0.15)
    raise RuntimeError("local_service_not_ready")


def seed_local_database():
    """Called only in a subprocess with an explicitly supplied temporary DB."""
    from sqlalchemy import select
    from backend.database import SessionLocal, validate_development_seed_configuration
    from backend.db_models import ApiClientRecord, CounterpartyRecord, TenantMembershipRecord
    from backend.tenant_registry import seed_development_tenant_registry
    from scripts.seed_counterparties import seed_development_counterparties

    validate_development_seed_configuration()
    with SessionLocal() as session:
        seed_development_tenant_registry(session)
        seed_development_counterparties(session)
        # Shared demo business IDs cannot prove cross-tenant 404; this fixture
        # gives the alternate tenant its own IDs in the new temporary DB only.
        for row in session.scalars(select(CounterpartyRecord).where(CounterpartyRecord.tenant_id == "tenant-demo-alt")):
            row.counterparty_id = "browser-alt-" + row.counterparty_id
        session.add(TenantMembershipRecord(id=secrets.token_hex(16), tenant_id="tenant-demo-alt",
            subject="risk-alt-browser", display_name="Local browser fixture", roles_json=["risk_manager"], status="active"))
        session.add(ApiClientRecord(id=secrets.token_hex(16), tenant_id="tenant-demo-alt", client_id="platform-console",
            name="Local browser fixture", status="active", key_id="browser-fixture", key_fingerprint="local-synthetic",
            qps_limit=50, concurrent_job_limit=10, daily_item_quota=50000, allowed_cidrs_json=[]))
        session.commit()


def verify_rehearsal_intake_boundary(output_dir: Path, raw: bytes, payload: dict) -> dict:
    """Retain strict intake diagnostics for the exact successful browser output."""
    source = output_dir / "intake-input"
    source.mkdir(mode=0o700)
    (source / INPUT_FILES["oidc"]).write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    checks = {}
    for target in ("pilot", "production"):
        diagnostic = output_dir / f"intake-{target}"
        manifest = intake_customer_evidence(
            source, diagnostic, target=target, source="local-oidc-rehearsal",
            commit_sha="local-rehearsal", tenant_id=payload["tenant_id"],
            execution_id=payload["test_run_id"], strict=True,
        )
        entry = next(item for item in manifest["entries"] if item["kind"] == "oidc")
        checks[target] = (
            manifest["status"] == entry["status"] == "invalid"
            and entry["errors"] == ["customer_evidence_scope_not_supported"]
            and entry["input_hash"] == digest
            and {path.name for path in diagnostic.iterdir()} == {"intake-manifest.json"}
        )
    return {"passed": all(checks.values()), "targets": checks, "input_sha256": digest}


def start_private_postgres(stack, local, bin_dir, env, log):
    """Use a new, Unix-socket-only cluster; never accept a caller's DSN."""
    env = {**env, "LC_ALL": "C"}
    bin_dir = bin_dir.resolve(strict=True)
    tools = {name: bin_dir / name for name in ("initdb", "postgres", "psql", "createdb")}
    if any(not path.is_file() or not os.access(path, os.X_OK) for path in tools.values()):
        raise ValueError("local_postgres_tools_unavailable")
    socket_dir = local / "s"
    socket_dir.mkdir(mode=0o700)
    cluster = local / "pg"
    role = "oidc_local_runner"
    database = "oidc_rehearsal"
    port = "55432"
    subprocess.run([tools["initdb"], "-D", cluster, "-U", role, "--auth-local=trust", "--auth-host=reject",
                    "--encoding=UTF8", "--locale=C"], cwd=local, env=env,
                   stdout=log, stderr=log, check=True, timeout=45)
    def confirm_stopped():
        if (cluster / "postmaster.pid").exists():
            raise RuntimeError("local_postgres_shutdown_unconfirmed")

    stack.callback(confirm_stopped)
    server = stack.enter_context(managed_process(
        [tools["postgres"], "-D", cluster, "-h", "", "-k", socket_dir, "-p", port],
        cwd=local, env=env, log=log, stop_signal=signal.SIGINT))
    client = ["-h", socket_dir, "-p", port, "-U", role, "-w"]
    query = ("SELECT json_build_array(current_setting('data_directory'),"
             "current_setting('listen_addresses'), current_user, current_setting('port'))")
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("local_postgres_exited")
        probe = subprocess.run([tools["psql"], *client, "-d", "postgres", "-XAt", "-v", "ON_ERROR_STOP=1", "-c", query],
                               cwd=local, env=env, capture_output=True, timeout=3)
        if probe.returncode == 0:
            if json.loads(probe.stdout) != [str(cluster), "", role, port]:
                raise RuntimeError("local_postgres_identity_mismatch")
            break
        time.sleep(0.15)
    else:
        raise RuntimeError("local_postgres_not_ready")
    subprocess.run([tools["createdb"], *client, database], cwd=local, env=env, stdout=log, stderr=log,
                   check=True, timeout=10)
    return f"postgresql+psycopg://{role}@/{database}?host={quote(str(socket_dir), safe='')}&port={port}"


def rehearse(output_dir: Path, node: str, browser: str | None, scenario: str, *, postgres_bin_dir: Path | None = None):
    output_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="fk-oidc-", dir="/tmp" if postgres_bin_dir else None) as directory, ExitStack() as stack:
        local = Path(directory).resolve()
        api_sock = stack.enter_context(reserve_socket())
        api_sock.listen(128)
        with reserve_socket() as web_sock:
            web_port = web_sock.getsockname()[1]
        app_url = f"http://127.0.0.1:{web_port}"
        fixture = SyntheticIdP(app_url, scenario)
        redirect_counts = {"responses": 0, "target_requests": 0}

        class RedirectHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                if self.path == "/api/v1/auth/me":
                    redirect_counts["responses"] += 1
                    self.send_response(302)
                    self.send_header("Location", "/api/v1/redirect-target")
                else:
                    if self.path == "/api/v1/redirect-target":
                        redirect_counts["target_requests"] += 1
                    self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), fixture.handler())
        fixture.issuer = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stack.callback(thread.join, 5)
        stack.callback(server.server_close)
        stack.callback(server.shutdown)
        # Do not inherit customer database, provider, secret or deployment env.
        env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH") if key in os.environ}
        env.update(APP_ENV="development", AUTH_MODE="oidc", AUTO_CREATE_SCHEMA="false",
                   DATABASE_URL=f"sqlite:///{local / 'rehearsal.db'}", STORAGE_BACKEND="local",
                   LOCAL_STORAGE_PATH=str(local / "uploads"), OIDC_ISSUER=fixture.issuer,
                   OIDC_JWKS_URL=fixture.issuer + "/jwks", OIDC_AUDIENCE="risk-platform-api")
        log = stack.enter_context((local / "services.log").open("w"))
        if postgres_bin_dir:
            env["DATABASE_URL"] = start_private_postgres(stack, local, postgres_bin_dir, env, log)
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env,
                       stdout=log, stderr=log, check=True, timeout=60)
        database_evidence = {"dialect": "sqlite"}
        if postgres_bin_dir:
            schema = subprocess.run([sys.executable, "-m", "scripts.check_schema"], cwd=ROOT, env=env,
                                    stdout=subprocess.PIPE, stderr=log, check=True, timeout=30)
            checked = json.loads(schema.stdout)
            if checked.get("dialect") != "postgresql" or checked.get("passed") is not True:
                raise RuntimeError("local_postgres_schema_not_verified")
            database_evidence = {"dialect": "postgresql", "at_head": True, "server_identity_verified": True}
        subprocess.run([sys.executable, "-c", "from scripts.oidc_browser_rehearsal import seed_local_database; seed_local_database()"],
                       cwd=ROOT, env=env, stdout=log, stderr=log, check=True, timeout=30)
        api = stack.enter_context(managed_process([sys.executable, "-m", "uvicorn", "backend.main:app", "--fd", str(api_sock.fileno()), "--no-access-log"],
            env=env, log=log, pass_fds=(api_sock.fileno(),)))
        api_url = f"http://127.0.0.1:{api_sock.getsockname()[1]}"
        wait_for(api_url + "/", api)
        proxy_url = api_url
        if scenario == "api-redirect":
            redirect_server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
            redirect_thread = threading.Thread(target=redirect_server.serve_forever, daemon=True)
            redirect_thread.start()
            stack.callback(redirect_thread.join, 5)
            stack.callback(redirect_server.server_close)
            stack.callback(redirect_server.shutdown)
            proxy_url = f"http://127.0.0.1:{redirect_server.server_port}"
        browser_tool_env = {key: value for key, value in env.items() if key in
                            ("PATH", "HOME", "TMPDIR", "NODE_PATH", "PLAYWRIGHT_BROWSERS_PATH")}
        web_env = {**browser_tool_env, "VITE_AUTH_MODE": "oidc", "VITE_OIDC_AUTHORITY": fixture.issuer,
                   "VITE_OIDC_CLIENT_ID": "platform-console", "VITE_OIDC_SCOPE": "openid profile offline_access",
                   "VITE_API_BASE_URL": "https://invalid.example/api/v1" if scenario == "invalid-api" else "/api/v1",
                   "VITE_API_PROXY_TARGET": proxy_url}
        web = stack.enter_context(managed_process([node, str(ROOT / "frontend/node_modules/vite/bin/vite.js"),
            str(ROOT / "frontend"), "--host", "127.0.0.1", "--port", str(web_port), "--strictPort", "--mode", "oidc-rehearsal"], env=web_env, log=log))
        wait_for(app_url, web)
        config = {"config_version": "customer-oidc-browser-config-v1", "app_url": app_url,
                  "issuer": fixture.issuer, "client_id": "platform-console", "environment": "local-synthetic",
                  "refresh_timeout_seconds": 9 if scenario == "deny-refresh" else 20,
                  "selectors": {"username": "input[name=username]", "password": "input[name=password]", "submit": "button[type=submit]"}, "accounts": {}}
        adapter_env = {**browser_tool_env, "CUSTOMER_EVIDENCE_OUTPUT": str(output_dir / "oidc-browser-rehearsal.json"),
                       "CUSTOMER_EVIDENCE_TARGET": "rehearsal", "CUSTOMER_EVIDENCE_TENANT_ID": "tenant-demo-hengxin",
                       "CUSTOMER_EXECUTION_ID": "local-" + secrets.token_hex(12), "CUSTOMER_OIDC_BROWSER_CONFIG": str(local / "config.json")}
        if browser:
            adapter_env["CUSTOMER_OIDC_BROWSER_EXECUTABLE"] = browser
        for name, account in fixture.accounts.items():
            username_key, password_key = "LOCAL_" + name.upper() + "_USER", "LOCAL_" + name.upper() + "_PASSWORD"
            config["accounts"][name] = {**account, "username_env": username_key, "password_env": password_key}
            adapter_env[username_key], adapter_env[password_key] = name, fixture.password
        if scenario == "wrong-password":
            adapter_env["LOCAL_OPERATOR_PASSWORD"] = "deliberately-wrong-local-password"
        (local / "config.json").write_text(json.dumps(config), encoding="utf-8")
        result = subprocess.run([node, str(ROOT / "scripts/customer_oidc_browser_adapter.cjs"), "--rehearsal"],
            cwd=local, env=adapter_env, capture_output=True, timeout=150)
        # No raw process output, logs, URLs, credentials or responses leave
        # the temporary fixture. Persist only adapter status and counters.
        payload_path = output_dir / "oidc-browser-rehearsal.json"
        raw = payload_path.read_bytes() if payload_path.is_file() else None
        payload = json.loads(raw) if raw is not None else None
        summary = {"schema_version": "oidc-browser-rehearsal-summary-v1", "evidence_scope": "local-synthetic-rehearsal",
                   "scenario": scenario, "adapter_exit_code": result.returncode, "passed": bool(payload and payload.get("passed")),
                   "observed": fixture.counts, "database": database_evidence, "release_authorized": False}
        if summary["passed"]:
            try:
                boundary = verify_rehearsal_intake_boundary(output_dir, raw, payload)
            except (OSError, ValueError, RuntimeError, KeyError, StopIteration):
                boundary = {"passed": False, "reason_code": "local_oidc_intake_diagnostic_failed"}
            summary["intake_boundary"] = boundary
            summary["passed"] = boundary["passed"]
        if scenario == "api-redirect":
            summary["redirect_observed"] = redirect_counts
    if postgres_bin_dir:
        summary["database"]["cluster_stopped"] = True
    with (output_dir / "summary.json").open("x", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
        handle.write("\n")
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path, help="New local output directory; never a customer intake directory")
    parser.add_argument("--node", default="node")
    parser.add_argument("--browser-executable")
    parser.add_argument("--postgres-bin-dir", type=Path, help="Use a fresh private PostgreSQL cluster with these preinstalled tools")
    parser.add_argument("--scenario", choices=SCENARIOS, default="success")
    args = parser.parse_args(argv)
    try:
        summary = rehearse(args.output_dir.resolve(), args.node, args.browser_executable, args.scenario,
                            postgres_bin_dir=args.postgres_bin_dir)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        print(json.dumps({"status": "failed", "reason_code": "local_oidc_browser_rehearsal_failed", "release_authorized": False}))
        return 2
    print(json.dumps(summary))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
