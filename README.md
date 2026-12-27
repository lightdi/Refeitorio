# Refeitório Estudantil

Sistema que registra quem almoça nos dois refeitórios do **IFSertãoPB, Campus Sousa** (Sede e São Gonçalo) e transforma esses registros em relatórios para a gestão e para a nutrição.

O aluno toca no próprio nome, num terminal na fila, antes de pegar o prato. Não há login nem bloqueio: o objetivo é contar refeições, não controlar o acesso.

> **Situação:** em desenvolvimento, em testes com dados fictícios. Ainda não está em uso com alunos.

## Telas

**Tela do aluno**, no terminal da fila:

![Lista de alunos fictícios com o botão Almoçar e o cardápio do dia](docs/capturas/tela-do-aluno.png)

**Painel do dia**, na área administrativa:

![Painel com o total de almoços, terminais e gráfico de duas semanas](docs/capturas/painel.png)

**Relatórios**, com filtros e exportação para Excel:

![Relatórios com gráficos por dia, refeitório e curso](docs/capturas/relatorios.png)

Todos os nomes e números das imagens são inventados.

## O que faz

- **Terminal:** registra o almoço em dois toques, sem teclado, e mostra o cardápio do dia com foto.
- **Funciona sem internet:** o almoço é gravado no próprio aparelho e enviado ao servidor quando a rede volta.
- **Alunos:** importação de planilha por turma, com prévia antes de gravar.
- **Cardápio:** cadastro da semana, com itens e fotos.
- **Relatórios:** refeições por dia, semana, mês, curso, turma, refeitório, prato e horário.
- **Permissões:** um perfil cuida do cardápio, e outro, dos alunos. Só o segundo e o superusuário veem dados por aluno.

## Como funciona

```mermaid
flowchart LR
    A[Terminal da Sede<br>Flask + SQLite] -- HTTPS, a cada 5 min --> S[Servidor<br>Django + PostgreSQL]
    B[Terminal de São Gonçalo<br>Flask + SQLite] -- HTTPS, a cada 5 min --> S
    S --> R[Área administrativa<br>e relatórios]
```

| Pasta | O que é |
|---|---|
| [`servidor/`](servidor) | Django 5.2 e PostgreSQL 17, com Docker Compose e Caddy. Área administrativa, sincronização e relatórios |
| [`terminal/`](terminal) | Flask e SQLite, direto no sistema de um TV Box com Armbian, sem Docker. Só a tela do aluno |
| [`testes-integrados/`](testes-integrados) | Roteiro de ponta a ponta, com o servidor e dois terminais |
| [`render/`](render) | Ambiente de teste no Render, só com dados fictícios |
| [`docs/`](docs) | Regras, modelo de dados e telas de referência |
| [`specs/`](specs) | Especificação de cada funcionalidade |

## Experimentar

Só com dados fictícios. Nunca use planilha ou nome de aluno de verdade para testar.

### Servidor

Precisa de Docker. Dentro de `servidor/`:

```bash
cp .env.exemplo .env
```

No `.env`, preencha `CHAVE_SECRETA` e `BANCO_SENHA` e mude `DEPURAR` para `1`, que libera os dados fictícios. Depois:

```bash
docker compose up -d --build
```

```bash
docker compose exec web python manage.py gerar_dados_ficticios
```

```bash
docker compose exec web python manage.py createsuperuser
```

Abra `http://localhost` e entre com o usuário criado. Se a porta 80 estiver ocupada, mude `PORTA_HTTP` no `.env`.

**Em produção, `DEPURAR` fica em `0`.**

### Terminal

Precisa de Python 3.11 ou mais novo. Dentro de `terminal/`:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m refeitorio_terminal.ficticios
```

```bash
.venv/bin/python -m refeitorio_terminal
```

Abra `http://127.0.0.1:8000`. Ao ligar, a tela pede para confirmar a data e a hora. Para ligá-lo a um servidor, veja `TERMINAL_SERVIDOR_URL` e `TERMINAL_TOKEN` em [`terminal/.env.exemplo`](terminal/.env.exemplo); as variáveis vêm do ambiente, porque o `.env` não é lido sozinho.

## Testes

No terminal, dentro de `terminal/`:

```bash
.venv/bin/pytest
```

No servidor, os testes usam um PostgreSQL de verdade. Os comandos dele e do roteiro de ponta a ponta estão em [`CLAUDE.md`](CLAUDE.md#comandos).

## Dados pessoais

O sistema lida com dados de menores de idade. Por isso:

- do aluno, guarda só matrícula, nome, curso, turma e situação, além dos registros de refeição;
- a planilha enviada é apagada depois da importação;
- planilhas, bancos, fotos enviadas e senhas **nunca** entram no repositório;
- cada terminal tem um token próprio, que pode ser revogado;
- toda exportação com nome de aluno fica registrada no servidor.

Se for contribuir, use sempre nomes inventados, como "Aluno Exemplo Almeida", inclusive em issues e capturas de tela.

## Situação das fases

| Fase | Situação |
|---|---|
| 1. Alunos, turmas e importação | Pronta |
| 2. Terminal | Pronta, em teste no aparelho |
| 3. Sincronização, cardápio e fotos | Pronta, em teste |
| 4. Relatórios | Pronta, em teste |
| 5. Piloto com uma turma | A fazer |

## Documentação

- [`INTENT.md`](INTENT.md): objetivo, escopo, critérios de pronto e questões em aberto
- [`docs/regras-e-dados.md`](docs/regras-e-dados.md): modelo de dados, sincronização, importação e relatórios
- [`docs/estado.md`](docs/estado.md): situação atual e pendências
- [`specs/LEIA-ME.md`](specs/LEIA-ME.md): como o trabalho é feito, do spec ao código
