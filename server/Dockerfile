# The server as one container. Everything it keeps is in /data; nothing runs as root.
FROM ghcr.io/astral-sh/uv:python3.14-trixie-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY jana ./jana

ENV PATH="/app/.venv/bin:$PATH" JANA_VAR=/data
USER 1000:1000
VOLUME /data
EXPOSE 8642
CMD ["python", "-m", "jana", "serve", "--host", "0.0.0.0"]
