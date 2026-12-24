# 001: esqueleto das duas aplicações

- **Fase:** 0
- **Situação:** Pronto
- **Depende de:** nenhum
- **Pode ser paralelo com:** nenhum

## Objetivo

As duas aplicações existem, instalam e rodam o `pytest`. É só estrutura, sem regra de negócio, então não passa pelo testador.

## Contrato

- `servidor/`: projeto Django `config`, com os aplicativos vazios `contas` e `cadastros`.
- `terminal/`: pacote `refeitorio_terminal`, com a função `criar_app(configuracao=None)`.
- Idioma `pt-br`, fuso `America/Fortaleza`, `USE_TZ` ligado.
- Versões das dependências fixadas. As de teste ficam num arquivo separado.
- O servidor lê do ambiente: `CHAVE_SECRETA`, `DEPURAR`, `HOSTS_PERMITIDOS`, `ORIGENS_CONFIAVEIS`, `BANCO_NOME`, `BANCO_USUARIO`, `BANCO_SENHA`, `BANCO_HOST`, `BANCO_PORTA` e `BANCO_TESTE_NOME`.
- O terminal lê do ambiente: `TERMINAL_BANCO` (caminho do SQLite) e `TERMINAL_PORTA` (padrão 8000).

## Critérios de aceite

- **CA-01:** Dado um ambiente limpo com Python 3.12, quando instalo o servidor, então `manage.py check` passa.
- **CA-02:** Dado um ambiente limpo com Python 3.11, quando instalo o terminal, então `criar_app()` devolve um app Flask.
- **CA-03:** Nas duas pastas, `pytest` roda sem erro de configuração, mesmo sem testes.

## Arquivos

- Criar: `servidor/manage.py`, `servidor/config/`, `servidor/contas/`, `servidor/cadastros/`, `servidor/requirements.txt`, `servidor/requirements-dev.txt`, `servidor/pytest.ini`, `servidor/config/settings_teste.py`, `servidor/.env.exemplo`, `terminal/refeitorio_terminal/__init__.py`, `terminal/requirements.txt`, `terminal/requirements-dev.txt`, `terminal/pytest.ini`, `terminal/.env.exemplo`
- Alterar: `CLAUDE.md` (Comandos)

## Fora deste spec

- Modelos, migrações, rotas, telas e Docker.

## Dúvidas

Nenhuma.
