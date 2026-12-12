FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock prd.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY mcp_server ./mcp_server

EXPOSE 8001

CMD ["uv", "run", "--no-dev", "python", "-m", "mcp_server.server"]
