"""Opt-in browser test with intercepted synthetic API responses only."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest

from scripts.oidc_browser_rehearsal import managed_process, reserve_socket, wait_for


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(os.getenv("RUN_POST_CREDIT_BROWSER_TESTS") != "1", reason="Opt-in browser rehearsal")
@pytest.mark.parametrize("failure", ["summary", "detail"])
def test_post_credit_refresh_failure_and_recovery(tmp_path, failure):
    with reserve_socket() as sock:
        port = sock.getsockname()[1]
    node = os.getenv("OIDC_TEST_NODE", "node")
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "NODE_PATH") if key in os.environ}
    env.update(VITE_AUTH_MODE="dev", VITE_API_BASE_URL="/api/v1", TEST_APP_URL=f"http://127.0.0.1:{port}",
               TEST_BROWSER=os.environ["OIDC_TEST_BROWSER_EXECUTABLE"], TEST_REFRESH_FAILURE=failure)
    with (tmp_path / "vite.log").open("w") as log:
        with managed_process([node, str(ROOT / "frontend/node_modules/vite/bin/vite.js"), str(ROOT / "frontend"),
                              "--host", "127.0.0.1", "--port", str(port), "--strictPort"], env=env, log=log) as vite:
            wait_for(env["TEST_APP_URL"], vite)
            result = subprocess.run([node, str(ROOT / "tests/post_credit_refresh_browser.cjs")],
                                    env=env, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
