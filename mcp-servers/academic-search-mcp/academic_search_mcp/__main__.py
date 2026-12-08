from mcp_common.server import create_server, run_server

if __name__ == "__main__":
    run_server(create_server("academic-search-mcp"), 8003)
