# 004: servidor em Docker

- **Fase:** 0
- **Situação:** Aprovado
- **Depende de:** 002
- **Pode ser paralelo com:** 005

## Objetivo

A parte administrativa sobe inteira com um comando: Django, PostgreSQL e Caddy.

## Contrato

- `GET /saude/`: sem login. Com o banco no ar, 200 e `{"situacao": "ok"}`. Sem banco, 503 e `{"situacao": "erro"}`, sem detalhe do erro na resposta.
- Serviços do Compose: `web` (Gunicorn, usuário sem privilégio), `banco` (PostgreSQL 17, com volume) e `proxy` (Caddy). Só o `proxy` publica porta.
- O banco usa localidade `en_US.utf8`, escrita no Compose. Com a localidade `C`, "INFORMÁTICA" e "Informática" não contariam como o mesmo nome.
- `ENDERECO_SITE` define o endereço do Caddy: `:80` no desenvolvimento, o domínio na VPS, com HTTPS automático.
- Ao subir, o `web` espera o banco, aplica as migrações e junta os estáticos, que o Caddy serve.
- Com `DEPURAR` desligado e sem `CHAVE_SECRETA`, o Django não sobe e diz o motivo (`ImproperlyConfigured`).

## Critérios de aceite

- **CA-01:** Dado o banco no ar, quando chamo `/saude/`, então recebo 200 e `ok`.
- **CA-02:** Dado o banco fora do ar, quando chamo `/saude/`, então recebo 503, sem detalhe interno.
- **CA-03:** Dado `DEPURAR` desligado e `CHAVE_SECRETA` vazia, quando o Django carrega, então falha com `ImproperlyConfigured`.
- **CA-04 (conferido à mão):** Dado um `.env` copiado do exemplo e preenchido, quando rodo `docker compose up -d`, então `/saude/` responde pelo Caddy, e um arquivo estático também.
- **CA-05 (conferido à mão):** Dado um dado gravado, quando rodo `docker compose down` e subo de novo, então ele continua lá.

## Arquivos

- Criar: `servidor/Dockerfile`, `servidor/.dockerignore`, `servidor/entrada.sh`, `servidor/Caddyfile`, `servidor/compose.yaml`, `servidor/config/views.py`, `servidor/config/tests/`
- Alterar: `servidor/config/settings.py`, `servidor/config/urls.py`, `servidor/.env.exemplo`, `CLAUDE.md` (Comandos)

## Fora deste spec

- VPS, domínio e backup (fase 5).

## Dúvidas

Nenhuma.
