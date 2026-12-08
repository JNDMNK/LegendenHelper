#!/bin/sh
set -e

if [ -z "$SECRET_KEY" ] || [ "$SECRET_KEY" = "CHANGE-ME" ]; then
  echo "FEHLER: SECRET_KEY ist nicht gesetzt (siehe .env.example)." >&2
  exit 1
fi

mkdir -p "$DATA_DIR/uploads" "$DATA_DIR/templates"

# Als root gestartet: Rechte setzen und Rechte abgeben (Unraid-Standard: nobody:users = 99:100)
if [ "$(id -u)" = "0" ]; then
  chown -R "${PUID:-99}:${PGID:-100}" "$DATA_DIR"
  exec setpriv --reuid="${PUID:-99}" --regid="${PGID:-100}" --clear-groups "$0" "$@"
fi

echo "Warte auf Datenbank und führe Migrationen aus …"
i=0
until alembic upgrade head; do
  i=$((i+1))
  if [ "$i" -ge 30 ]; then echo "Datenbank nicht erreichbar." >&2; exit 1; fi
  sleep 2
done

exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${APP_PORT:-8083}" \
  --proxy-headers \
  --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-*}" \
  --workers 1
