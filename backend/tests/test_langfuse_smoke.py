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
