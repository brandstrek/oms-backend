FROM node:24-slim AS dashboard
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend .
RUN npm run build

FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /bin/uv
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
COPY --from=dashboard /app/static/app static/app
RUN DJANGO_SETTINGS_MODULE=config.settings.development python manage.py collectstatic --noinput \
    && useradd --system --uid 10001 oms && mkdir -p var/media && chown -R oms var
USER oms
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "docker/healthcheck.py"]
CMD ["gunicorn", "config.wsgi", "--bind=0.0.0.0:8000", "--workers=2", "--threads=4", "--access-logfile=-"]
