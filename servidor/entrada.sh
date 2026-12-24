#!/bin/sh
# Se o banco ainda não responder, sai com erro e o Docker tenta de novo.
set -e

python manage.py migrate --noinput
python manage.py collectstatic --noinput

exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3
