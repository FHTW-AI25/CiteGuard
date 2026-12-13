"""Google login for AUTH_MODE=prod: OpenID Connect, authorization code flow with PKCE (TDD §8).

1. `/auth/google/login` creates a state, a nonce and a PKCE verifier, keeps
   them in a short-lived signed cookie and redirects to Google.
2. Google redirects back to `/auth/google/callback` with a code and the state.
   The state must match the cookie, which stops another site from completing
   a login in the user's browser.
3. The code and the verifier are exchanged for an ID token, whose signature
   (Google's published keys), issuer, audience, expiry and nonce are checked.

Built on PyJWT and httpx2, which the backend already uses, instead of Authlib:
the flow needs two HTTP calls and one JWT check, and Authlib's Starlette
integration would add a server-side session middleware for the state.
"""

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from urllib.parse import urlencode

import httpx2
import jwt
from anyio import to_thread

AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs"
# Google's discovery document names the first; the second also appears in ID tokens.
ISSUERS = ["https://accounts.google.com", "accounts.google.com"]
SCOPES = "openid email profile"

FLOW_TTL = timedelta(minutes=10)
FLOW_TYPE = "google_flow"
FLOW_ALGORITHM = "HS256"
HTTP_TIMEOUT = 10.0


class GoogleLoginError(Exception):
    """The login cannot be completed. `reason` is passed to the frontend."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True)
class LoginFlow:
    state: str
    nonce: str
    code_verifier: str


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    name: str | None


def new_flow() -> LoginFlow:
    # 48 bytes give a 64-character verifier; RFC 7636 allows 43 to 128.
    return LoginFlow(
        secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    )


def code_challenge(code_verifier: str) -> str:
    """The S256 challenge of RFC 7636: unpadded base64url of the verifier's SHA-256."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def encode_flow(flow: LoginFlow, key: str, now: datetime) -> str:
    """The flow cookie: signed against forgery, and typed so it is never an access token."""
    claims = {
        "typ": FLOW_TYPE,
        "state": flow.state,
        "nonce": flow.nonce,
        "cv": flow.code_verifier,
        "iat": now,
        "exp": now + FLOW_TTL,
    }
    return jwt.encode(claims, key, algorithm=FLOW_ALGORITHM)


def decode_flow(token: str, key: str) -> LoginFlow:
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[FLOW_ALGORITHM],
            options={"require": ["typ", "state", "nonce", "cv", "exp"]},
        )
    except jwt.InvalidTokenError as exc:
        raise GoogleLoginError("google_login_failed", f"flow cookie: {exc}") from exc
    if claims["typ"] != FLOW_TYPE:
        raise GoogleLoginError("google_login_failed", "flow cookie has the wrong type")
    return LoginFlow(claims["state"], claims["nonce"], claims["cv"])


class SigningKeys(Protocol):
    """What `jwt.PyJWKClient` provides; tests substitute their own keys."""

    def get_signing_key_from_jwt(self, token: str) -> jwt.PyJWK: ...


class GoogleOAuth:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        *,
        signing_keys: SigningKeys | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.client_id = client_id
        self._client_secret = client_secret
        self.redirect_uri = redirect_uri
        # Caches Google's keys and fetches them again when a token names an unknown key.
        self._signing_keys = signing_keys or jwt.PyJWKClient(JWKS_URI, lifespan=3600)
        self._transport = transport

    def authorization_url(self, flow: LoginFlow) -> str:
        query = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": SCOPES,
            "state": flow.state,
            "nonce": flow.nonce,
            "code_challenge": code_challenge(flow.code_verifier),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"{AUTHORIZATION_ENDPOINT}?{urlencode(query)}"

    async def exchange_code(self, code: str, code_verifier: str) -> str:
        """Return the ID token for an authorization code."""
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": code_verifier,
            "client_id": self.client_id,
            "client_secret": self._client_secret,
            "redirect_uri": self.redirect_uri,
        }
        try:
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=HTTP_TIMEOUT
            ) as client:
                response = await client.post(TOKEN_ENDPOINT, data=form)
        except httpx2.HTTPError as exc:
            raise GoogleLoginError("google_login_failed", f"token request: {exc}") from exc
        if response.status_code != 200:
            # The body names the OAuth error (e.g. invalid_grant), never a secret.
            raise GoogleLoginError(
                "google_login_failed", f"token request: {response.status_code} {response.text}"
            )
        id_token = response.json().get("id_token")
        if not isinstance(id_token, str):
            raise GoogleLoginError("google_login_failed", "token response has no id_token")
        return id_token

    async def verify_id_token(self, id_token: str, nonce: str) -> GoogleIdentity:
        try:
            # PyJWKClient fetches over blocking HTTP, so it runs in a worker thread.
            key = await to_thread.run_sync(self._signing_keys.get_signing_key_from_jwt, id_token)
            claims = jwt.decode(
                id_token,
                key.key,
                algorithms=["RS256"],
                audience=self.client_id,
                issuer=ISSUERS,
                options={"require": ["iss", "aud", "sub", "iat", "exp"]},
            )
        except jwt.PyJWTError as exc:
            raise GoogleLoginError("google_login_failed", f"ID token: {exc}") from exc
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise GoogleLoginError("google_login_failed", "ID token nonce does not match")
        email = claims.get("email")
        if not isinstance(email, str) or claims.get("email_verified") is not True:
            raise GoogleLoginError("email_unverified", "Google account has no verified email")
        name = claims.get("name")
        return GoogleIdentity(
            sub=str(claims["sub"]),
            email=email.strip().lower(),
            name=name if isinstance(name, str) else None,
        )
