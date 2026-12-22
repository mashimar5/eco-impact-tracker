# One image for both services and the setup scripts.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY db db
COPY plm_service plm_service
COPY tracker tracker
COPY scripts scripts
ENV PATH="/app/.venv/bin:$PATH"
