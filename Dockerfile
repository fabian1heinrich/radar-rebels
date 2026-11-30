FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv
FROM docker.io/library/python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 AS base

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_SERVER_FILE_WATCHER_TYPE=none \
    HOME=/tmp

FROM base AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

FROM dependencies AS test
RUN uv sync --locked --no-install-project --no-cache
COPY src/ src/
COPY .streamlit/config.toml .streamlit/
COPY tests/ tests/
# The database test rebuilds emitters.sqlite from its generator; the CLI test reads the example config.
COPY tools/build_emitter_db.py tools/
COPY pipelines/ pipelines/
# The registry tests load the example job plugin.
COPY examples/ examples/
USER 10001:10001
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider", "-q"]

# Browser end-to-end test: headless Chromium drives a running app container and fails on any
# request to a host other than the app itself. Built only for CI; never part of the runtime image.
FROM dependencies AS e2e
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
# Exactly the e2e group (Playwright) plus dev (pytest); the app's own dependencies are removed.
RUN uv sync --locked --no-install-project --no-cache --only-group e2e --only-group dev
# Chromium and its system libraries need root at build time; files stay world-readable.
# Playwright's bundled Node driver needs libatomic, which the slim base image lacks.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && chmod -R a+rX "$PLAYWRIGHT_BROWSERS_PATH"
COPY tests_e2e/ tests_e2e/
USER 10001:10001
ENV RR_BASE_URL=http://127.0.0.1:8501 \
    RR_SCREENSHOT_DIR=/tmp/shots
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider", "-v", "-rA", "tests_e2e"]

FROM base AS runtime
COPY --from=dependencies /app/.venv /app/.venv
COPY src/ src/
COPY pipelines/ pipelines/
COPY .streamlit/config.toml .streamlit/
USER 10001:10001
EXPOSE 8501
HEALTHCHECK --interval=10s --timeout=4s --start-period=5s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=3).read()"]
ENTRYPOINT ["python", "-m", "streamlit", "run", "src/radar_rebels/app.py", "--server.address=0.0.0.0", "--server.port=8501"]
