FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    NESTLOG_DATA_DIR=/data

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY manage.py docker-entrypoint.sh ./
COPY nestlog ./nestlog
RUN NESTLOG_SECRET_KEY=build-only python manage.py collectstatic --noinput \
    && useradd --uid 1000 --home-dir /app --no-create-home nestlog \
    && mkdir -p /data && chown nestlog /data

USER nestlog
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz', timeout=4)"

ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["web"]
