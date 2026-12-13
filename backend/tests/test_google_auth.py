"""Google login (W1-09, AUTH_MODE=prod). Google is replaced by a local key pair and
a mock transport, so no test reaches the network; W4-06 checks a real account.
"""

import asyncio
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.api.google_auth import FLOW_COOKIE
from app.auth.google import (
    TOKEN_ENDPOINT,
    GoogleLoginError,
    GoogleOAuth,
    LoginFlow,
    code_challenge,
    decode_flow,
    encode_flow,
)
from app.auth.session import ACCESS_COOKIE, REFRESH_COOKIE
from app.db.models import User
from app.main import create_app
from app.settings import Settings

KEY = SecretStr("k" * 32)
CLIENT_ID = "client.apps.googleusercontent.com"
REDIRECT_URI = "http://localhost:8000/api/v1/auth/google/callback"
FRONTEND = "http://localhost:5173"
SUB = "109876543210"
NOW = datetime.now(UTC)

_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_public_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(_private_key.public_key(), as_dict=True)


class LocalKeys:
    """Stands in for Google's published keys."""

    def get_signing_key_from_jwt(self, token: str) -> jwt.PyJWK:
        return jwt.PyJWK({**_public_jwk, "kid": "test", "alg": "RS256"})


def id_token(nonce: str, /, **overrides: Any) -> str:
    claims: dict[str, Any] = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": SUB,
        "email": "Ada@Example.org",
        "email_verified": True,
        "name": "Ada Lovelace",
        "nonce": nonce,
        "iat": NOW,
        "exp": NOW + timedelta(hours=1),
    }
    claims.update(overrides)
    claims = {name: value for name, value in claims.items() if value is not None}
    return jwt.encode(claims, _private_key, algorithm="RS256", headers={"kid": "test"})


def google(handler: Callable[[httpx2.Request], httpx2.Response] | None = None) -> GoogleOAuth:
    return GoogleOAuth(
        CLIENT_ID,
        "client-secret",
        REDIRECT_URI,
        signing_keys=LocalKeys(),
        transport=httpx2.MockTransport(handler or (lambda request: httpx2.Response(500))),
    )


def prod_settings() -> Settings:
    return Settings(
        auth_mode="prod",
        jwt_secret_key=KEY,
        google_client_id=CLIENT_ID,
        google_client_secret=SecretStr("client-secret"),
        google_redirect_uri=REDIRECT_URI,
        frontend_url=FRONTEND + "/",
    )


# --- The protocol pieces -------------------------------------------------------


def test_code_challenge_matches_rfc_7636() -> None:
    # Appendix B of RFC 7636.
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert code_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_authorization_url() -> None:
    flow = LoginFlow("the-state", "the-nonce", "v" * 64)
    url = urlsplit(google().authorization_url(flow))
    assert (
        f"{url.scheme}://{url.netloc}{url.path}" == "https://accounts.google.com/o/oauth2/v2/auth"
    )
    query = {name: values[0] for name, values in parse_qs(url.query).items()}
    assert query == {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": "the-state",
        "nonce": "the-nonce",
        "code_challenge": code_challenge("v" * 64),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }


def test_flow_cookie_round_trip_and_tampering() -> None:
    flow = LoginFlow("s", "n", "v")
    token = encode_flow(flow, KEY.get_secret_value(), NOW)
    assert decode_flow(token, KEY.get_secret_value()) == flow
    with pytest.raises(GoogleLoginError):
        decode_flow(token, "other" * 8)
    with pytest.raises(GoogleLoginError):
        decode_flow(encode_flow(flow, KEY.get_secret_value(), NOW - timedelta(hours=1)), "k" * 32)


def test_exchange_code_sends_the_verifier() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"id_token": "the-id-token", "access_token": "x"})

    assert asyncio.run(google(handler).exchange_code("the-code", "the-verifier")) == "the-id-token"
    (request,) = seen
    assert str(request.url) == TOKEN_ENDPOINT
    form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
    assert form == {
        "grant_type": "authorization_code",
        "code": "the-code",
        "code_verifier": "the-verifier",
        "client_id": CLIENT_ID,
        "client_secret": "client-secret",
        "redirect_uri": REDIRECT_URI,
    }


def test_exchange_code_rejects_an_error_response() -> None:
    client = google(lambda request: httpx2.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(GoogleLoginError, match="invalid_grant"):
        asyncio.run(client.exchange_code("c", "v"))


def test_verify_id_token() -> None:
    identity = asyncio.run(google().verify_id_token(id_token("n"), "n"))
    assert (identity.sub, identity.email, identity.name) == (SUB, "ada@example.org", "Ada Lovelace")


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"nonce": "other"}, "google_login_failed"),
        ({"aud": "someone-else"}, "google_login_failed"),
        ({"iss": "https://evil.example"}, "google_login_failed"),
        ({"exp": NOW - timedelta(minutes=5)}, "google_login_failed"),
        ({"email_verified": False}, "email_unverified"),
        ({"email": None}, "email_unverified"),
    ],
)
def test_verify_id_token_rejects(overrides: dict[str, Any], reason: str) -> None:
    with pytest.raises(GoogleLoginError) as caught:
        asyncio.run(google().verify_id_token(id_token("n", **overrides), "n"))
    assert caught.value.reason == reason


def test_verify_id_token_rejects_another_key() -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode(
        jwt.decode(id_token("n"), options={"verify_signature": False}),
        other,
        algorithm="RS256",
    )
    with pytest.raises(GoogleLoginError):
        asyncio.run(google().verify_id_token(forged, "n"))


# --- The routes ----------------------------------------------------------------


def test_dev_mode_has_no_google_routes() -> None:
    with TestClient(create_app(Settings(jwt_secret_key=KEY))) as client:
        assert client.get("/api/v1/auth/google/login").status_code == 404


@pytest.fixture
def client(migrated: URL, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", migrated.render_as_string(hide_password=False))
    with TestClient(create_app(prod_settings()), follow_redirects=False) as client:
        yield client


def start_login(client: TestClient, **claims: Any) -> dict[str, str]:
    """Run /login, make Google answer for its nonce, and return the callback query."""
    response = client.get("/api/v1/auth/google/login")
    assert response.status_code == 302
    query = {k: v[0] for k, v in parse_qs(urlsplit(response.headers["location"]).query).items()}
    token = id_token(query["nonce"], **claims)
    client.app.state.google = google(  # type: ignore[attr-defined]
        lambda request: httpx2.Response(200, json={"id_token": token})
    )
    return {"code": "the-code", "state": query["state"]}


def callback(client: TestClient, params: dict[str, str]) -> tuple[str, list[str]]:
    response = client.get("/api/v1/auth/google/callback", params=params)
    assert response.status_code == 302
    return response.headers["location"], response.headers.get_list("set-cookie")


def users(url: URL) -> list[User]:
    async def run() -> list[User]:
        engine = create_async_engine(url)
        try:
            async with AsyncSession(engine) as session:
                return list((await session.scalars(select(User))).all())
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_login_creates_the_user_and_signs_in(client: TestClient, migrated: URL) -> None:
    response = client.get("/api/v1/auth/google/login")
    flow_header = response.headers["set-cookie"].lower()
    assert "path=/api/v1/auth/google;" in flow_header
    assert "httponly" in flow_header and "samesite=lax" in flow_header
    client.cookies.clear()

    location, cookies = callback(client, start_login(client))
    assert location == f"{FRONTEND}/projects"
    assert {c.split("=", 1)[0] for c in cookies} == {FLOW_COOKIE, ACCESS_COOKIE, REFRESH_COOKIE}
    me = client.get("/api/v1/auth/me").json()
    assert (me["email"], me["display_name"], me["auth_provider"]) == (
        "ada@example.org",
        "Ada Lovelace",
        "google",
    )
    (user,) = users(migrated)
    assert (user.external_sub, user.password_hash) == (SUB, None)


def test_second_login_updates_the_same_user(client: TestClient, migrated: URL) -> None:
    callback(client, start_login(client))
    location, _ = callback(client, start_login(client, email="ada@new.example", name="Ada"))
    assert location == f"{FRONTEND}/projects"
    (user,) = users(migrated)
    assert (user.email, user.display_name) == ("ada@new.example", "Ada")


def test_flow_cookie_is_single_use(client: TestClient) -> None:
    params = start_login(client)
    callback(client, params)
    client.cookies.delete(ACCESS_COOKIE)
    location, _ = callback(client, params)
    assert location == f"{FRONTEND}/login?error=google_login_failed"


@pytest.mark.parametrize(
    "change",
    [
        {"state": "forged"},
        {"code": None},
        {"error": "access_denied"},
    ],
)
def test_callback_failures_do_not_sign_in(
    client: TestClient, change: dict[str, str | None]
) -> None:
    params = {**start_login(client), **change}
    location, cookies = callback(client, {k: v for k, v in params.items() if v is not None})
    reason = "access_denied" if "error" in change else "google_login_failed"
    assert location == f"{FRONTEND}/login?error={reason}"
    assert not [c for c in cookies if c.startswith((ACCESS_COOKIE, REFRESH_COOKIE))]


def test_callback_without_flow_cookie_fails(client: TestClient) -> None:
    params = start_login(client)
    client.cookies.delete(FLOW_COOKIE)
    location, _ = callback(client, params)
    assert location == f"{FRONTEND}/login?error=google_login_failed"


def test_email_of_another_account_is_refused(client: TestClient) -> None:
    callback(client, start_login(client))
    location, _ = callback(client, start_login(client, sub="another-google-account"))
    assert location == f"{FRONTEND}/login?error=email_taken"


def test_unverified_email_is_refused(client: TestClient, migrated: URL) -> None:
    location, _ = callback(client, start_login(client, email_verified=False))
    assert location == f"{FRONTEND}/login?error=email_unverified"
    assert users(migrated) == []
