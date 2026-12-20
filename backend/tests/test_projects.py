"""The projects API and its ownership check (W1-10)."""

import asyncio
import json
import re
import uuid
from collections.abc import Iterator

import asyncpg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.engine import URL

from app.db.base import generate_uuidv7
from app.main import create_app
from app.settings import Settings

PROJECTS = "/api/v1/projects"


@pytest.fixture
def client(migrated: URL, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", migrated.render_as_string(hide_password=False))
    app = create_app(Settings(jwt_secret_key=SecretStr("k" * 32)))
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def sign_in(client: TestClient, name: str) -> None:
    """Register a new user, which replaces the session cookies of the previous one."""
    client.cookies.clear()
    body = {"email": f"{name}@example.org", "password": "correct horse battery"}
    assert client.post("/api/v1/auth/dev/register", json=body).status_code == 201


def create(client: TestClient, title: str = "My thesis") -> str:
    response = client.post(PROJECTS, json={"title": title})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_create_then_read(client: TestClient) -> None:
    sign_in(client, "ada")
    response = client.post(PROJECTS, json={"title": "  Vision transformers  "})
    assert response.status_code == 201
    project = response.json()
    assert set(project) == {"id", "title", "created_at"}
    assert project["title"] == "Vision transformers"
    assert uuid.UUID(project["id"]).version == 7
    assert client.get(f"{PROJECTS}/{project['id']}").json() == project


def test_workspace_is_the_project_id(client: TestClient, migrated: URL) -> None:
    sign_in(client, "ada")
    project_id = create(client)

    async def workspace() -> object:
        dsn = migrated.set(drivername="postgresql").render_as_string(hide_password=False)
        conn = await asyncpg.connect(dsn)
        try:
            return await conn.fetchval("SELECT lightrag_workspace FROM projects")
        finally:
            await conn.close()

    assert asyncio.run(workspace()) == project_id


def test_list_is_newest_first_and_only_own(client: TestClient) -> None:
    sign_in(client, "ada")
    assert client.get(PROJECTS).json() == []
    first, second = create(client, "first"), create(client, "second")
    assert [p["id"] for p in client.get(PROJECTS).json()] == [second, first]
    sign_in(client, "bob")
    assert client.get(PROJECTS).json() == []


def test_another_users_project_looks_like_a_missing_one(client: TestClient) -> None:
    sign_in(client, "ada")
    project_id = create(client)
    sign_in(client, "bob")
    foreign = client.get(f"{PROJECTS}/{project_id}")
    missing = client.get(f"{PROJECTS}/{generate_uuidv7()}")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()
    assert foreign.json()["code"] == "not_found"


def test_a_project_cannot_be_created_for_someone_else(client: TestClient) -> None:
    sign_in(client, "ada")
    ada = client.get("/api/v1/auth/me").json()["id"]
    sign_in(client, "bob")
    client.post(PROJECTS, json={"title": "mine", "owner_id": ada})
    assert [p["title"] for p in client.get(PROJECTS).json()] == ["mine"]


def test_every_route_needs_a_session(client: TestClient) -> None:
    for response in (
        client.get(PROJECTS),
        client.post(PROJECTS, json={"title": "x"}),
        client.get(f"{PROJECTS}/{generate_uuidv7()}"),
    ):
        assert response.status_code == 401
        assert response.json()["code"] == "unauthorized"


@pytest.mark.parametrize("title", ["", "   ", "x" * 201, "nul\x00", "two\nlines", None, "\ud800"])
def test_invalid_titles_are_422(client: TestClient, title: str | None) -> None:
    sign_in(client, "ada")
    # Encoded here, because the client cannot send the lone surrogate itself.
    body = json.dumps({"title": title})
    response = client.post(PROJECTS, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_longest_title_and_unicode_are_accepted(client: TestClient) -> None:
    sign_in(client, "ada")
    title = "Größe 論文 🎓".ljust(200, "x")
    project_id = create(client, title)
    assert client.get(f"{PROJECTS}/{project_id}").json()["title"] == title


@pytest.mark.parametrize("project_id", ["not-a-uuid", str(uuid.uuid4())])
def test_an_id_that_is_not_a_uuidv7_is_422(client: TestClient, project_id: str) -> None:
    sign_in(client, "ada")
    assert client.get(f"{PROJECTS}/{project_id}").status_code == 422


def test_every_project_scoped_route_checks_the_owner(client: TestClient) -> None:
    """Fails when a route below /projects/{project_id} is added without the check.

    Requests go out without a body: the owner check runs before body validation,
    so an unchecked route answers something other than this 404.
    """
    sign_in(client, "ada")
    project_id = create(client)
    sign_in(client, "bob")
    paths = client.get("/openapi.json").json()["paths"]
    scoped = [
        (method, path)
        for path, operations in paths.items()
        if path.startswith(f"{PROJECTS}/{{")
        for method in operations
    ]
    assert ("get", f"{PROJECTS}/{{project_id}}") in scoped
    for method, path in scoped:
        url = path.replace("{project_id}", project_id)
        url = re.sub(r"{\w+}", str(generate_uuidv7()), url)
        response = client.request(method, url)
        assert response.status_code == 404, f"{method} {path}"
        assert response.json()["detail"] == "No project with this ID", f"{method} {path}"
