# Image for running the LED control server unattended (see devdocs/deploy-benbecula-plan.md).
# Build from the repository root, which is what compose.yaml does:
#   docker build -f server/Dockerfile -t robdobsn/arborealanimation .

# ---- Web UI ----
FROM node:22-slim AS ui
WORKDIR /app/server/frontend
COPY server/frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY server/frontend/ ./
# vite writes the built UI to ../static
RUN npm run build

# ---- Server ----
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# The layout under /app matches the repository: the server finds config.yaml,
# patterns/ and projects/ relative to its own source.
WORKDIR /app/server
COPY server/pyproject.toml server/README.md ./
COPY server/src ./src
RUN uv sync --no-dev && .venv/bin/python -c "import cv2, numpy, pandas, ledcontrolserver"
COPY config.yaml /app/config.yaml
COPY patterns /app/patterns
COPY --from=ui /app/server/static ./static
RUN .venv/bin/python -m compileall -q /app/patterns src

ENV ARBOREALANIMATION_PROJECT=tree \
    ARBOREALANIMATION_PORT=8000
EXPOSE 8000
CMD [".venv/bin/ledcontrolserver", "--no-reload"]
