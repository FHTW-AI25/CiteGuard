"""API settings, read from environment variables.

Only the process environment is read, not a `.env` file: compose passes the
variables to the container, and locally `uv run --env-file .env ...` does the
same. Names are matched case-insensitively; values are not.
"""

from typing import Annotated, Literal, Self

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# TDD §8: a 256-bit signing key. AUTH_MODE=prod requires one; dev makes a random one if unset.
MIN_JWT_SECRET_BYTES = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        extra="ignore",
        # Empty variables count as unset: compose passes `GOOGLE_CLIENT_ID: ""`
        # when the value is missing from .env.
        env_ignore_empty=True,
        # A failed check is printed at startup; it must not print the secrets.
        hide_input_in_errors=True,
    )

    # Any value other than these two is rejected, so a typo such as "prod"
    # cannot turn the production check below off.
    environment: Literal["development", "production"] = "development"
    auth_mode: Literal["dev", "prod"] = "dev"

    jwt_secret_key: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None

    # Where the browser lands after Google login (TDD §8). The callback is a
    # top-level navigation, so the API redirects instead of answering JSON.
    frontend_url: str = "http://localhost:5173"

    # Browser origins allowed to call the API with cookies, comma-separated.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("frontend_url")
    @classmethod
    def _check_frontend_url(cls, url: str) -> str:
        if not url.startswith(("http://", "https://")):
            raise ValueError("FRONTEND_URL must start with http:// or https://")
        return url.rstrip("/")

    @field_validator("cors_origins")
    @classmethod
    def _check_origins(cls, origins: list[str]) -> list[str]:
        if "*" in origins:
            raise ValueError(
                "CORS_ORIGINS cannot be '*': the API sends cookies, so list each origin"
            )
        # A browser sends the Origin header without a trailing slash.
        return [origin.rstrip("/") for origin in origins]

    @model_validator(mode="after")
    def _check_auth_mode(self) -> Self:
        """The fail-closed startup check of TDD §8."""
        if self.auth_mode == "dev" and self.environment == "production":
            raise ValueError(
                "AUTH_MODE=dev is not allowed when ENVIRONMENT=production; use AUTH_MODE=prod"
            )
        if self.auth_mode == "prod":
            required = {
                "GOOGLE_CLIENT_ID": self.google_client_id,
                "GOOGLE_CLIENT_SECRET": self.google_client_secret,
                "GOOGLE_REDIRECT_URI": self.google_redirect_uri,
                "JWT_SECRET_KEY": self.jwt_secret_key,
            }
            missing = [name for name, value in required.items() if value is None]
            if missing:
                raise ValueError("AUTH_MODE=prod needs " + ", ".join(missing))
        # Also checked in dev: a short key is as weak there, and PyJWT warns about it.
        if (
            self.jwt_secret_key is not None
            and len(self.jwt_secret_key.get_secret_value().encode()) < MIN_JWT_SECRET_BYTES
        ):
            raise ValueError(
                f"JWT_SECRET_KEY must be at least {MIN_JWT_SECRET_BYTES} bytes (256 bits)"
            )
        return self
