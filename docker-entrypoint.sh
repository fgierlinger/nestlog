#!/bin/sh
# Usage: web | scheduler | manage <command> [args...]
set -eu

case "${1:-web}" in
  web)
    mkdir -p "$NESTLOG_DATA_DIR"
    python manage.py migrate --noinput
    # The control socket would go to $HOME (/app, read-only for nestlog); unused.
    exec gunicorn nestlog.wsgi --bind 0.0.0.0:8000 --workers 2 --access-logfile - \
      --no-control-socket
    ;;
  scheduler)
    exec python manage.py scheduler
    ;;
  manage)
    shift
    exec python manage.py "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
