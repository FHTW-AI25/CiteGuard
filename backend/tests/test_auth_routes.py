"""The auth routes (W1-09): login, refresh and logout, and dev routes absent in prod.

Each database test gets its own migrated database from conftest.py.
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.auth.demo_user import (
    DEMO_EMAIL,
    DEMO_PASSWORD,
    DemoUserRefusedError,
    ensure_demo_user,
)
from app.auth.session import ACCESS_COOKIE, REFRESH_COOKIE
from app.auth.tokens import REUSE_GRACE
from app.main import create_app
from app.settings import Settings

KEY = SecretStr("k" * 32)
GOOGLE_CLIENT_ID = "client.apps.googleusercontent.com"
EMAIL = "ada@example.org"
PASSWORD = "correct horse battery"


def prod_settings(environment: Literal["development", "production"] = "development") -> Settings:
    return Settings(
        environment=environment,
        auth_mode="prod",
        jwt_secret_key=KEY,
        google_client_id=GOOGLE_CLIENT_ID,
        google_client_secret=SecretStr("secret"),
        google_redirect_uri="http://localhost:8000/api/v1/auth/google/callback",
    )


@contextmanager
def app_client(settings: Settings | None = None) -> Iterator[TestClient]:
    """A client without a database: the lifespan runs, but nothing connects."""
    app = create_app(settings or Settings(jwt_secret_key=KEY))
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def use_refresh_token(client: TestClient, token: str | None) -> None:
    """Replace the refresh cookie, as a second browser tab or an attacker would send it."""
    client.cookies.delete(REFRESH_COOKIE)
    client.cookies.set(REFRESH_COOKIE, token or "", path="/api/v1/auth")


@pytest.fixture
def client(migrated: URL, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", migrated.render_as_string(hide_password=False))
    app = create_app(Settings(jwt_secret_key=KEY))
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def register(client: TestClient, email: str = EMAIL) -> None:
    response = client.post("/api/v1/auth/dev/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text


def set_cookie_headers(response: object) -> list[str]:
    return response.headers.get_list("set-cookie")  # type: ignore[attr-defined, no-any-return]


# --- No database ---------------------------------------------------------------


def test_config_in_dev() -> None:
    with app_client() as client:
        response = client.get("/api/v1/auth/config")
    assert response.json() == {"mode": "dev", "google_client_id": None}


def test_prod_has_no_dev_routes() -> None:
    with app_client(prod_settings()) as client:
        assert client.get("/api/v1/auth/config").json() == {
            "mode": "prod",
            "google_client_id": GOOGLE_CLIENT_ID,
        }
        for path in ("/api/v1/auth/dev/login", "/api/v1/auth/dev/register"):
            response = client.post(path, json={"email": EMAIL, "password": PASSWORD})
            assert response.status_code == 404
        assert not [path for path in client.app.openapi()["paths"] if "/auth/dev/" in path]  # type: ignore[attr-defined]


def test_me_without_cookie_is_401() -> None:
    with app_client() as client:
        response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_forged_access_cookie_is_401() -> None:
    with app_client() as client:
        client.cookies.set(ACCESS_COOKIE, "not.a.jwt", path="/api/v1")
        assert client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {"email": "no-at-sign", "password": PASSWORD},
        {"email": "a@b", "password": "short"},
        {"email": "a@b", "password": "x" * 1025},
    ],
)
def test_register_validates(body: dict[str, str]) -> None:
    with app_client() as client:
        response = client.post("/api/v1/auth/dev/register", json=body)
    assert response.status_code == 422
    assert PASSWORD not in response.text


def test_logout_without_cookies_succeeds() -> None:
    with app_client() as client:
        assert client.post("/api/v1/auth/logout").status_code == 204


def test_dev_without_key_uses_a_random_one(caplog: pytest.LogCaptureFixture) -> None:
    first, second = create_app(Settings()), create_app(Settings())
    assert first.state.jwt_key != second.state.jwt_key
    assert len(first.state.jwt_key) >= 32
    assert "JWT_SECRET_KEY is not set" in caplog.text


# --- With the database ---------------------------------------------------------


def test_register_signs_in(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/dev/register",
        json={"email": "  Ada@Example.ORG ", "password": PASSWORD, "display_name": "Ada"},
    )
    assert response.status_code == 201
    assert response.json()["email"] == EMAIL
    me = client.get("/api/v1/auth/me").json()
    assert me["email"] == EMAIL
    assert me["display_name"] == "Ada"
    assert me["auth_provider"] == "dev_local"


def test_register_twice_is_409(client: TestClient) -> None:
    register(client)
    response = client.post(
        "/api/v1/auth/dev/register", json={"email": EMAIL.upper(), "password": PASSWORD}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "email_taken"


def test_cookie_attributes(client: TestClient) -> None:
    response = client.post("/api/v1/auth/dev/register", json={"email": EMAIL, "password": PASSWORD})
    cookies = {header.split("=", 1)[0]: header.lower() for header in set_cookie_headers(response)}
    assert "path=/api/v1;" in cookies[ACCESS_COOKIE]
    assert "path=/api/v1/auth;" in cookies[REFRESH_COOKIE]
    for header in cookies.values():
        assert "httponly" in header
        assert "samesite=lax" in header
        # Not production, so not Secure: the dev stack runs on plain http.
        assert "secure" not in header


@pytest.mark.parametrize("email", [EMAIL, "nobody@example.org"])
def test_failed_login_always_costs_one_password_check(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, email: str
) -> None:
    """Otherwise the faster answer tells which addresses are registered."""
    register(client)
    checked: list[str] = []

    def verify(password_hash: str, password: str) -> bool:
        checked.append(password_hash)
        return False

    monkeypatch.setattr("app.auth.passwords.verify_password", verify)
    response = client.post("/api/v1/auth/dev/login", json={"email": email, "password": "wrong"})
    assert response.status_code == 401
    assert response.json()["code"] == "invalid_credentials"
    assert len(checked) == 1
    assert checked[0].startswith("$argon2id$")


def test_login(client: TestClient) -> None:
    register(client)
    client.cookies.clear()
    response = client.post("/api/v1/auth/dev/login", json={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["email"] == EMAIL
    assert client.get("/api/v1/auth/me").json()["email"] == EMAIL


def test_wrong_password_and_unknown_email_look_the_same(client: TestClient) -> None:
    register(client)
    client.cookies.clear()
    wrong = client.post("/api/v1/auth/dev/login", json={"email": EMAIL, "password": "nope"})
    unknown = client.post(
        "/api/v1/auth/dev/login", json={"email": "who@example.org", "password": PASSWORD}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["code"] == "invalid_credentials"
    assert not set_cookie_headers(wrong)


def test_refresh_rotates(client: TestClient) -> None:
    register(client)
    old_refresh = client.cookies.get(REFRESH_COOKIE)
    response = client.post("/api/v1/auth/refresh")
    assert response.status_code == 200
    assert response.json()["email"] == EMAIL
    new_refresh = client.cookies.get(REFRESH_COOKIE)
    assert new_refresh not in (None, old_refresh)
    assert client.get("/api/v1/auth/me").status_code == 200

    # The rotated token no longer works. Within the grace window this does not
    # revoke the new token, so the session survives two tabs refreshing at once.
    use_refresh_token(client, old_refresh)
    assert client.post("/api/v1/auth/refresh").status_code == 401
    use_refresh_token(client, new_refresh)
    assert client.post("/api/v1/auth/refresh").status_code == 200
    assert REUSE_GRACE.total_seconds() > 0


def test_refresh_without_cookie_is_401(client: TestClient) -> None:
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_logout_revokes(client: TestClient) -> None:
    register(client)
    refresh_token = client.cookies.get(REFRESH_COOKIE)
    response = client.post("/api/v1/auth/logout")
    assert response.status_code == 204
    cleared = set_cookie_headers(response)
    assert any(h.startswith(f"{ACCESS_COOKIE}=") and "Path=/api/v1;" in h for h in cleared)
    assert any(h.startswith(f"{REFRESH_COOKIE}=") and "Path=/api/v1/auth;" in h for h in cleared)
    assert client.get("/api/v1/auth/me").status_code == 401

    use_refresh_token(client, refresh_token)
    assert client.post("/api/v1/auth/refresh").status_code == 401


# --- Demo account --------------------------------------------------------------


def _ensure_demo(url: URL, settings: Settings) -> bool:
    async def run() -> bool:
        engine = create_async_engine(url)
        try:
            async with AsyncSession(engine) as session:
                return await ensure_demo_user(session, settings)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_demo_user_can_log_in(migrated: URL, client: TestClient) -> None:
    assert _ensure_demo(migrated, Settings()) is True
    assert _ensure_demo(migrated, Settings()) is False
    response = client.post(
        "/api/v1/auth/dev/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}
    )
    assert response.status_code == 200


@pytest.mark.parametrize(
    "settings",
    [
        prod_settings(),
        prod_settings("production"),
    ],
)
def test_demo_user_is_refused_outside_dev(settings: Settings) -> None:
    async def run() -> None:
        # Refused before the session is used, so no database is needed.
        await ensure_demo_user(None, settings)  # type: ignore[arg-type]

    with pytest.raises(DemoUserRefusedError):
        asyncio.run(run())
