# syntax=docker/dockerfile:1
# Образ NOC Bridge — шлюза «мониторинг сети → GLPI».
# Двухэтапная сборка: зависимости ставятся в отдельном слое builder,
# итоговый образ содержит только интерпретатор, библиотеки и код.

FROM python:3.12-slim AS builder
WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim

ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="noc-bridge" \
      org.opencontainers.image.description="Шлюз Alertmanager -> GLPI: автоматическое создание и решение заявок техподдержки" \
      org.opencontainers.image.version="${APP_VERSION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=${APP_VERSION}

# Приложение работает от непривилегированного пользователя
RUN useradd --create-home --uid 10001 noc

COPY --from=builder /install /usr/local
WORKDIR /srv
COPY app ./app

USER noc
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" || exit 1

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "--access-logfile", "-", "app.wsgi:application"]
