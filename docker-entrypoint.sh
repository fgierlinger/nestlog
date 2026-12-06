#!/bin/sh
# Usage: web | manage <command> [args...]
set -eu

case "${1:-web}" in
  web)
    mkdir -p "$NESTLOG_DATA_DIR"
    python manage.py migrate --noinput
    exec gunicorn nestlog.wsgi --bind 0.0.0.0:8000 --workers 2 --access-logfile -
    ;;
  manage)
    shift
    exec python manage.py "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
