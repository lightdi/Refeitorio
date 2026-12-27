#!/usr/bin/env bash
# Roda a suíte completa de uma aplicação em 4 partes simultâneas e mostra só o resumo.
# Uso, na raiz da cópia de trabalho: .claude/scripts/testar.sh servidor|terminal [pasta]
set -u
app="${1:-}"
raiz="${2:-$PWD}"
case "$app" in servidor | terminal) ;; *) echo "uso: testar.sh servidor|terminal [pasta]" >&2; exit 2 ;; esac
cd "$raiz/$app" || exit 2

saida="$(mktemp -d)"
trap 'rm -rf "$saida"' EXIT
export BANCO_SENHA="${BANCO_SENHA:-teste}"
# Os testes nunca acertam o relógio da máquina.
export TERMINAL_AJUSTAR_RELOGIO=/bin/true
base="t$(basename "$(realpath "$raiz")" | tr -cd 'a-zA-Z0-9' | tr 'A-Z' 'a-z')_$$"

# Distribui os arquivos do maior para o menor, sempre na parte mais leve.
if [ "$app" = servidor ]; then padrao='*/tests/*'; else padrao='./tests/*'; fi
find . -path './.venv*' -prune -o -path "$padrao" -name 'test_*.py' -printf '%s %P\n' | sort -rn |
  awk -v d="$saida" '{m=1; for(i=2;i<=4;i++) if(c[i]+0<c[m]+0) m=i; c[m]+=$1; print $2 > (d "/parte" m)}'
total=$(cat "$saida"/parte? 2>/dev/null | wc -l)
[ "$total" -gt 0 ] || { echo "nenhum teste encontrado em $PWD" >&2; exit 2; }

pids=()
for i in 1 2 3 4; do
  [ -s "$saida/parte$i" ] || continue
  # shellcheck disable=SC2046
  BANCO_TESTE_NOME="${base}_$i" .venv/bin/pytest -q --tb=short -p no:cacheprovider $(cat "$saida/parte$i") >"$saida/log$i" 2>&1 &
  pids+=("$!:$i")
done
falhou=0
for p in "${pids[@]}"; do
  if ! wait "${p%%:*}"; then falhou=1; echo "== parte ${p##*:} falhou"; tail -n 60 "$saida/log${p##*:}"; fi
done
echo "$app: $total arquivos de teste"
tail -qn1 "$saida"/log?
exit $falhou
