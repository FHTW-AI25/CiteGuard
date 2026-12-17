import pytest
from pydantic import ValidationError

from app.settings import Settings

PROD = {
    "GOOGLE_CLIENT_ID": "client-id",
    "GOOGLE_CLIENT_SECRET": "client-secret",
    "GOOGLE_REDIRECT_URI": "https://citeguard.example/api/v1/auth/google/callback",
    "JWT_SECRET_KEY": "x" * 32,
}


def set_env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_defaults_are_development() -> None:
    settings = Settings()
    assert settings.environment == "development"
    assert settings.auth_mode == "dev"
    assert settings.cors_origins == ["http://localhost:5173"]


def test_dev_auth_is_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, ENVIRONMENT="production", AUTH_MODE="dev")
    with pytest.raises(ValidationError, match="AUTH_MODE=dev is not allowed"):
        Settings()


def test_production_without_auth_mode_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # AUTH_MODE defaults to dev, so production must set it explicitly.
    set_env(monkeypatch, ENVIRONMENT="production")
    with pytest.raises(ValidationError, match="AUTH_MODE=dev is not allowed"):
        Settings()


@pytest.mark.parametrize("value", ["prod", "Production", "staging"])
def test_unknown_environment_is_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    set_env(monkeypatch, ENVIRONMENT=value)
    with pytest.raises(ValidationError, match="environment"):
        Settings()


def test_prod_auth_in_production_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, ENVIRONMENT="production", AUTH_MODE="prod", **PROD)
    assert Settings().auth_mode == "prod"


@pytest.mark.parametrize("missing", sorted(PROD))
def test_prod_auth_needs_every_secret(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    values = {name: value for name, value in PROD.items() if name != missing}
    set_env(monkeypatch, AUTH_MODE="prod", **values)
    with pytest.raises(ValidationError, match=f"AUTH_MODE=prod needs {missing}"):
        Settings()


def test_empty_variable_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, AUTH_MODE="prod", **{**PROD, "GOOGLE_CLIENT_ID": ""})
    with pytest.raises(ValidationError, match="needs GOOGLE_CLIENT_ID"):
        Settings()


def test_prod_auth_needs_a_256_bit_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    # The development default from the compose file is too short.
    set_env(
        monkeypatch,
        AUTH_MODE="prod",
        **{**PROD, "JWT_SECRET_KEY": "dev_jwt_secret_replace_in_prod"},
    )
    with pytest.raises(ValidationError, match="at least 32 bytes"):
        Settings()


def test_cors_origins_are_comma_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, CORS_ORIGINS="http://localhost:5173/, https://citeguard.example")
    assert Settings().cors_origins == ["http://localhost:5173", "https://citeguard.example"]


def test_cors_wildcard_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, CORS_ORIGINS="*")
    with pytest.raises(ValidationError, match="cannot be '\\*'"):
        Settings()


def test_secrets_are_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, AUTH_MODE="prod", **PROD)
    assert PROD["JWT_SECRET_KEY"] not in repr(Settings())


def test_secrets_are_not_in_startup_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    # Few and short values, so pydantic would not truncate them in the message.
    set_env(monkeypatch, AUTH_MODE="prod", JWT_SECRET_KEY="s3cret")
    with pytest.raises(ValidationError, match="needs GOOGLE_CLIENT_ID") as error:
        Settings()
    assert "s3cret" not in str(error.value)


def test_dev_auth_also_needs_a_256_bit_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, JWT_SECRET_KEY="too short")
    with pytest.raises(ValidationError, match="at least 32 bytes"):
        Settings()
