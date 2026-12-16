from unittest.mock import patch

import pytest

from app.langfuse_smoke import main


@pytest.mark.parametrize(
    ("public_key", "secret_key"),
    [(None, None), ("test-public", ""), ("", "test-secret")],
)
def test_missing_key_skips_sdk_initialization(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    public_key: str | None,
    secret_key: str | None,
) -> None:
    for name, value in [("LANGFUSE_PUBLIC_KEY", public_key), ("LANGFUSE_SECRET_KEY", secret_key)]:
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)

    with patch("app.langfuse_smoke.Langfuse") as client:
        main()

    client.assert_not_called()
    assert "tracing skipped" in capsys.readouterr().out


@pytest.mark.parametrize("error", [RuntimeError("unauthorized"), ConnectionError("unreachable")])
def test_authentication_errors_use_friendly_message(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "test-secret")
    with patch("app.langfuse_smoke.Langfuse") as client:
        client.return_value.auth_check.side_effect = error
        with pytest.raises(SystemExit, match="Check the endpoint and project keys"):
            main()
        client.return_value.shutdown.assert_called_once()
