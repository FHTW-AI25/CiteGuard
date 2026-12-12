import pytest

from app.settings import Settings


@pytest.fixture(autouse=True)
def clean_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's shell environment out of the settings tests."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
