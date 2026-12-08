import os

from fastmcp import FastMCP
from fastmcp.server.auth import StaticTokenVerifier
from starlette.requests import Request
from starlette.responses import JSONResponse


def create_server(name: str) -> FastMCP:
    token = os.environ.get("MCP_SERVICE_TOKEN")

    if not token or not token.strip():
        raise RuntimeError("MCP_SERVICE_TOKEN is required")

    auth = StaticTokenVerifier(tokens={token: {"client_id": "citeguard-internal", "scopes": []}})

    server = FastMCP(name, auth=auth)

    @server.custom_route("/health", methods=["GET"])
    async def health_check(request: Request) -> JSONResponse:
        return JSONResponse({"status": "healthy"})

    return server


def run_server(server: FastMCP, port: int) -> None:
    server.run(
        transport="streamable-http",
        host="0.0.0.0",
        port=port,
        path="/mcp",
    )
