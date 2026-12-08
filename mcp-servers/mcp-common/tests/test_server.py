import pytest
from starlette.testclient import TestClient

from mcp_common.server import create_server


def test_server_requires_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_SERVICE_TOKEN", raising=False)

    with pytest.raises(RuntimeError, match="MCP_SERVICE_TOKEN"):
        create_server("test-server")


def test_create_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_SERVICE_TOKEN", "test-token")

    server = create_server("test-server")

    assert server.name == "test-server"


def test_health_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_SERVICE_TOKEN", "test-token")
    server = create_server("test-server")

    with TestClient(server.http_app(path="/mcp")) as client:
        response = client.get("/health")

        assert response.status_code == 200
        assert response.json() == {"status": "healthy"}


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong-token"},
    ],
)
def test_unauthorized(
    monkeypatch: pytest.MonkeyPatch,
    headers: dict[str, str],
) -> None:
    monkeypatch.setenv("MCP_SERVICE_TOKEN", "test-token")
    server = create_server("test-server")

    with TestClient(server.http_app(path="/mcp")) as client:
        response = client.get("/mcp", headers=headers)

        assert response.status_code == 401


def test_list_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_SERVICE_TOKEN", "test-token")
    server = create_server("test-server")

    @server.tool
    def example_tool() -> str:
        return "example"

    headers = {
        "Authorization": "Bearer test-token",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-03-26",
    }

    with TestClient(
        server.http_app(
            path="/mcp",
            stateless_http=True,
            json_response=True,
        )
    ) as client:
        response = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/list",
                "params": {},
            },
        )

        assert response.status_code == 200
        tools = response.json()["result"]["tools"]
        assert any(tool["name"] == "example_tool" for tool in tools)
