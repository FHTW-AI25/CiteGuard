from latex_mcp.bibtex import resolve_bibtex_key
from latex_mcp.diff import generate_latex_diff
from latex_mcp.parser import parse_latex_section
from mcp_common.server import create_server, run_server


def main() -> None:
    server = create_server("latex-mcp")

    server.tool(parse_latex_section)
    server.tool(resolve_bibtex_key)
    server.tool(generate_latex_diff)

    run_server(server, 8001)


if __name__ == "__main__":
    main()
