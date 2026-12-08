# ---------- Stufe 1: Frontend bauen ----------
FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build   # schreibt nach /build/backend/static

# ---------- Stufe 2: Laufzeit ----------
FROM python:3.12-slim-bookworm
ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    PUID=99 \
    PGID=100 \
    APP_PORT=8083 \
    MALLOC_ARENA_MAX=2

WORKDIR /app
# Texterkennung (OCR) für gescannte Pläne und Fotos; Schriften für den PDF-Export
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu \
    fonts-crosextra-carlito fonts-liberation fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

COPY backend/ ./
COPY --from=frontend /build/backend/static ./static
COPY docker/entrypoint.sh /entrypoint.sh
# Läuft als root an, setzt Rechte auf /data und wechselt dann auf PUID:PGID (Unraid: 99:100)
RUN chmod +x /entrypoint.sh && mkdir -p /data && chmod -R a+rX /app

EXPOSE 8083
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('APP_PORT','8083'), timeout=4)" || exit 1
ENTRYPOINT ["/entrypoint.sh"]
