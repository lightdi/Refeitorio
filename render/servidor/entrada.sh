#!/bin/bash
# Entrada do servidor no ambiente de teste do Render.
set -euo pipefail
source /render/comum.sh
exigir ADMIN_USUARIO ADMIN_SENHA CHAVE_SECRETA BANCO_SENHA

export DEPURAR=0 ATRAS_DO_PROXY=1
export HOSTS_PERMITIDOS="${RENDER_EXTERNAL_HOSTNAME:-}"
export ORIGENS_CONFIAVEIS="https://${RENDER_EXTERNAL_HOSTNAME:-}"

# Cada passo só cria o que falta.
python manage.py migrate --noinput
# O comando recusa rodar fora do desenvolvimento: DEPURAR=1 vale só para ele.
DEPURAR=1 python manage.py gerar_dados_ficticios
python manage.py shell -c "$(cat /render/cardapios.py)"
python manage.py shell -c "$(cat /render/superusuario.py)"
unset ADMIN_SENHA

gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 2 &
caddy run --config /render/Caddyfile --adapter caddyfile &
vigiar
