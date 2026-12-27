#!/bin/bash
# Entrada do terminal no ambiente de teste do Render.
set -euo pipefail
source /render/comum.sh
exigir ACESSO_USUARIO ACESSO_SENHA

# O Caddy só aceita 72 bytes, e letra com acento conta 2.
if [ "$(printf '%s' "$ACESSO_SENHA" | wc -c)" -gt 72 ]; then
    echo "ACESSO_SENHA é longa demais: o limite é de 72 bytes, e letra com acento conta 2." >&2
    exit 1
fi

# Pela entrada padrão, para a senha não aparecer na lista de processos.
ACESSO_HASH=$(printf '%s\n' "$ACESSO_SENHA" | caddy hash-password)
export ACESSO_HASH
unset ACESSO_SENHA

# A tela vem antes, porque é ela que cria o banco.
python -m refeitorio_terminal &
python -m refeitorio_terminal.sincronizar &
caddy run --config /render/Caddyfile --adapter caddyfile &
vigiar
