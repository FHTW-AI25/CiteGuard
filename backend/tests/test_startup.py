"""The "done when" of W1-08: uvicorn refuses to start with AUTH_MODE=dev in production."""

import os
import subprocess
import sys


def run(args: list[str], **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_uvicorn_refuses_dev_auth_in_production() -> None:
    # If the check failed, uvicorn would keep serving and the timeout would fail the test.
    result = run(
        ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "0"],
        ENVIRONMENT="production",
        AUTH_MODE="dev",
    )
    assert result.returncode != 0
    assert "AUTH_MODE=dev is not allowed when ENVIRONMENT=production" in result.stderr


def test_app_loads_with_development_defaults() -> None:
    result = run(["-c", "import app.main"], ENVIRONMENT="development", AUTH_MODE="dev")
    assert result.returncode == 0, result.stderr
