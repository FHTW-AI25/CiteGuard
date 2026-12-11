FROM python:3.12-slim AS builder

WORKDIR /app

RUN pip install --no-cache-dir uv

ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1

COPY pyproject.toml uv.lock VERSION ./
COPY backend/pyproject.toml backend/
COPY contracts/pyproject.toml contracts/
COPY mcp-servers/latex-mcp/pyproject.toml mcp-servers/latex-mcp/
COPY mcp-servers/corpus-rag-mcp/pyproject.toml mcp-servers/corpus-rag-mcp/
COPY mcp-servers/academic-search-mcp/pyproject.toml mcp-servers/academic-search-mcp/
COPY mcp-servers/mcp-common/pyproject.toml mcp-servers/mcp-common/

RUN uv sync --frozen --no-dev --no-install-workspace --package corpus-rag-mcp

COPY mcp-servers/mcp-common/mcp_common mcp-servers/mcp-common/mcp_common
COPY contracts/citeguard_contracts contracts/citeguard_contracts
COPY mcp-servers/corpus-rag-mcp/corpus_rag_mcp mcp-servers/corpus-rag-mcp/corpus_rag_mcp

RUN uv sync --frozen --no-dev --no-editable --package corpus-rag-mcp

FROM python:3.12-slim AS runtime

RUN groupadd --gid 10001 app && \
    useradd --uid 10001 --gid app --create-home app

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1

USER app

EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=3)"

CMD ["python", "-m", "corpus_rag_mcp"]