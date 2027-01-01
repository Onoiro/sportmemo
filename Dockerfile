FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/usr/local \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Системные библиотеки:
#   libpq5, postgresql-client — psycopg и pg_isready для healthcheck
#   libgl1, libglib2.0-0 — OpenCV (этап 3, но образ готовим сразу)
#   libjpeg62-turbo, zlib1g — Pillow
#   curl — healthcheck
#
# `build-essential` здесь нет: все зависимости приходят колёсами
# (psycopg[binary], Pillow, numpy, pillow-heif), компилятор не нужен.
# В образе он стоил ~250 МБ, и столько же занимал его слой в кеше
# сборки — на сервере стейджа с 15 ГБ это было лишним.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
        postgresql-client \
        libgl1 \
        libglib2.0-0 \
        libjpeg62-turbo \
        zlib1g \
        curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Зависимости отдельным слоем: пересобираются только при изменении lock-файла
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

COPY . .

# Манифест статики нужен образу: при DEBUG=False хранилище с манифестом
# отдаёт 500 на любом {% static %}, если `staticfiles.json` нет.
# Команда не ходит ни в БД, ни в S3 — ей хватает дефолтов настроек.
RUN python manage.py collectstatic --noinput

RUN adduser --disabled-password --gecos "" --uid 1000 appuser \
    && mkdir -p /app/staticfiles /app/media \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

# Два воркера — безопасный дефолт для 2 vCPU, даже если compose
# не переопределит команду. Локальная разработка берёт runserver
# из docker-compose.yml.
CMD ["gunicorn", "-w", "2", "--max-requests", "500", "--timeout", "60", "-b", "0.0.0.0:8000", "--access-logfile", "-", "--error-logfile", "-", "config.wsgi:application"]
