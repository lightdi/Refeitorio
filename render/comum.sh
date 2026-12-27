# Usado pelos dois scripts de entrada. Só para o ambiente de teste do Render.

# Para antes de qualquer outra coisa, dizendo o que falta. Vazia conta como ausente.
exigir() {
    local nome falta=0
    for nome in "$@"; do
        if [[ -z ${!nome:-} ]]; then
            echo "Falta a variável $nome. Preencha no Render e suba de novo." >&2
            falta=1
        fi
    done
    ((falta == 0)) || exit 1
}

# Assim que o primeiro processo em segundo plano terminar, o contêiner para com erro,
# e o Render o sobe de novo. Ao desligar, sai na hora.
vigiar() {
    trap 'exit 0' TERM INT
    wait -n || true  # sem o `|| true`, o `set -e` sairia antes do aviso
    echo "Um processo parou: o contêiner vai parar." >&2
    exit 1
}
