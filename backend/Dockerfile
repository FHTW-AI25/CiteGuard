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

ARG UV_EXTRAS=""

RUN uv sync --frozen --no-dev --no-install-workspace --package citeguard-backend ${UV_EXTRAS}

COPY backend/app backend/app
COPY contracts/citeguard_contracts contracts/citeguard_contracts

RUN uv sync --frozen --no-dev --no-editable --package citeguard-backend ${UV_EXTRAS}

FROM python:3.12-slim AS runtime

RUN groupadd --gid 10001 app && \
    useradd --uid 10001 --gid app --create-home app

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1

USER app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
