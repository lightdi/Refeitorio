# 006: endereços do servidor e do backup no terminal

- **Fase:** 0
- **Situação:** Aprovado
- **Depende de:** 005
- **Pode ser paralelo com:** 003 ou 004

## Objetivo

Cada terminal guarda na configuração o endereço do servidor e o do backup, que pode estar habilitado ou não. É só configuração, sem comportamento, então não passa pelo testador.

## Contrato

`criar_app()` lê do ambiente, e o dicionário `configuracao` continua valendo mais:

| Variável | Padrão | Valor em `app.config` |
|---|---|---|
| `TERMINAL_SERVIDOR_URL` | vazio | texto |
| `TERMINAL_BACKUP_HABILITADO` | `0` | `True` só com `1` |
| `TERMINAL_BACKUP_URL` | vazio | texto |

## Critérios de aceite (conferidos rodando)

- **CA-01:** Sem as variáveis, o terminal sobe, com endereços vazios e backup desabilitado.
- **CA-02:** Com as variáveis, os valores chegam ao `app.config`.

## Arquivos

- Alterar: `terminal/refeitorio_terminal/__init__.py`, `terminal/.env.exemplo`, `INTENT.md`, `docs/regras-e-dados.md`, `CLAUDE.md`

## Fora deste spec

- Usar os endereços, conferir se são válidos e guardar os tokens. Entra com a sincronização (fase 3) e com o backup.

## Dúvidas

Nenhuma.
