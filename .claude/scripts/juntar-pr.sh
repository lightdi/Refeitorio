#!/usr/bin/env bash
# Junta um PR ao development. Recusa qualquer outro destino, inclusive o main.
# Uso: juntar-pr.sh NUMERO COMMIT_REVISADO
set -euo pipefail

numero="${1:-}"
revisado="${2:-}"
recusar() { echo "RECUSADO: $1" >&2; exit 1; }

[[ "$numero" =~ ^[0-9]+$ ]] || recusar "informe o número do PR"
[[ "$revisado" =~ ^[0-9a-f]{40}$ ]] || recusar "informe o commit revisado, com 40 caracteres"

IFS=$'\t' read -r estado rascunho destino origem commit repo_origem repo_destino < <(
  gh api "repos/{owner}/{repo}/pulls/$numero" --jq \
    '[.state, .draft, .base.ref, .head.ref, .head.sha, (.head.repo.full_name // "nenhum"), .base.repo.full_name] | map(tostring) | @tsv'
) || recusar "não consegui ler o PR $numero"

[[ "$destino" == "development" ]] || recusar "o destino é '$destino', e só development é permitido"
[[ "$estado" == "open" ]] || recusar "o PR não está aberto"
[[ "$rascunho" == "false" ]] || recusar "o PR é rascunho"
[[ "$repo_origem" == "$repo_destino" ]] || recusar "o PR vem de outro repositório"
[[ "$origem" == spec/* ]] || recusar "o branch '$origem' não começa com spec/"
[[ "$commit" == "$revisado" ]] || recusar "o PR mudou depois da revisão (agora em $commit)"

gh api -X PUT "repos/{owner}/{repo}/pulls/$numero/merge" \
  -f merge_method=merge -f sha="$revisado" --jq '"Junto ao development: " + .sha'
