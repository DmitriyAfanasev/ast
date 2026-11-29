FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONPATH=/app/backend:/app/bot PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
WORKDIR /app
# Playwright's bundled Node requires libatomic before install --with-deps can run.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libatomic1 \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    libjpeg62-turbo libopenjp2-7 fonts-dejavu-core ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --no-install-project && pip install --break-system-packages selenium 2>&1 | tail -3
RUN uv run --no-sync playwright install --with-deps chromium
COPY backend/app ./backend/app
COPY backend/migrations ./backend/migrations
COPY bot/telegram_bot ./bot/telegram_bot
COPY templates ./templates
COPY alembic.ini ./
RUN mkdir -p /data/documents && useradd --create-home ast && chown -R ast:ast /app /data/documents
USER ast
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
