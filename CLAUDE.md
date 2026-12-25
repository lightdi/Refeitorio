# Refeitório Estudantil: IFSertãoPB, Campus Sousa

Sistema que registra quem almoça nos dois refeitórios do campus, Sede e São Gonçalo, a 17 km um do outro. São duas aplicações principais e um serviço de apoio:

- **`servidor/`**: Django + PostgreSQL, em contêiner numa VPS. Área administrativa, API de sincronização e relatórios.
- **`terminal/`**: Flask + SQLite, direto no Armbian do TV Box, sem Docker, um por refeitório. Só a tela do aluno, em modo quiosque.
- **`backup/`** (para depois do piloto, ainda não existe): serviço simples em outra máquina da rede interna. Só guarda e devolve os dados do terminal, e cada terminal pode ter o seu habilitado ou não.

Leia antes de codar:

- `INTENT.md`: objetivo, escopo, critérios de pronto, fases e questões em aberto.
- `docs/regras-e-dados.md`: modelo de dados, sincronização, importação e relatórios.
- `docs/tela-aluno/`: visual aprovado da tela do aluno.
- `docs/administrativo/`: telas de referência da área administrativa.

## Stack

| Parte | Escolha |
|---|---|
| Servidor | Python 3.12+, Django 5.2 LTS, PostgreSQL 17 com `psycopg`, Gunicorn, Caddy, Docker Compose |
| Fotos | Pillow, só no servidor |
| Interface administrativa | Templates do Django + Bootstrap 5, sem etapa de build |
| Gráficos | Apache ECharts, só no servidor |
| Planilhas | openpyxl para `.xlsx`, xlrd para `.xls` |
| Terminal | Python 3.11+, Flask servido por `waitress`, SQLite, HTML, CSS e JavaScript puros |

O terminal não usa Docker. Roda num ambiente virtual do Python, como serviço do systemd. Nunca use o servidor embutido do Flask (`flask run`) no TV Box, só no desenvolvimento.

Não acrescente React, Vue, Tailwind, Node, Celery ou Redis. Se achar que precisa de uma dependência nova, explique o motivo e pergunte antes.

## Regras que não podem ser quebradas

1. **O terminal funciona sem internet.** A tela só fala com o Flask local. Nenhum clique do aluno espera a VPS.
2. **Grava local primeiro.** O aviso "Registrado" só aparece depois do commit no SQLite.
3. **Nada de teclado no terminal.** Tudo funciona com toque ou mouse. Sem hover, duplo clique ou gesto obrigatório. Alvos de toque com pelo menos 48 px.
4. **O terminal é leve.** Sem framework JavaScript, CDN ou fonte externa. Todo arquivo é servido localmente.
5. **A tela do aluno não tem cadastro nem link para a área administrativa.**
6. **Matrícula é a chave do aluno**, sempre como texto. Aluno nunca é apagado: fica inativo e mantém o histórico.
7. **Todo registro guarda** data, hora, refeição, tipo, refeitório e a turma do aluno naquele dia.
8. **Só o almoço é usado agora**, mas café e janta já existem no modelo e no cadastro de cardápio.
9. **Nada pode incentivar o uso de celular pelo aluno na escola**, porque a lei restringe.

## Dados pessoais

Há menores de idade no sistema. Por isso:

- Guarde do aluno só matrícula, nome, curso, turma e situação. Ignore as outras colunas da planilha.
- Apague a planilha enviada depois da importação.
- Planilhas reais ficam só em `dados/`, que o Git ignora. Bancos SQLite e backups também são ignorados.
- Leia de `dados/` só o necessário para entender o formato: cabeçalhos e tipos das colunas. Prefira um script que não mostre nomes.
- **Nunca copie dado real de aluno** para código, teste, fixture, seed, exemplo, documento, log ou commit. Invente nomes e matrículas, como "Aluno Exemplo Almeida".
- Teste de importação gera a planilha fictícia na hora, em pasta temporária.
- Nunca use `git add -f` nem afrouxe o `.gitignore` sem perguntar. Antes de cada commit, confira a lista de arquivos.
- Nunca coloque segredo no Git.
- Use HTTPS entre terminal e servidor, com um token por terminal que possa ser revogado.

## Convenções

- Código, banco, interface e commits em português. Nomes de código sem acento.
- Fuso `America/Fortaleza`. Data e hora com fuso em todo lugar.
- Regra de negócio fica em `services.py`, não em view nem em template.
- Permissões pelos grupos do Django. Confira no servidor, não só escondendo o botão.
- Configuração por variável de ambiente, com um `.env.exemplo` versionado.

## Como trabalhar

O caminho é sempre: **intent, dúvidas, specs, testes, código**. O passo a passo está em `specs/LEIA-ME.md`. Leia antes de começar uma fase.

1. Questione o `INTENT.md` e resolva as dúvidas com o responsável antes de escrever spec.
2. Escreva os specs só da fase atual, pequenos e desacoplados, e espere o ok.
3. Para cada spec aprovado, chame o agente `testador` e só depois o `codificador`.
4. Depois chame o `revisor`. Ele confere, abre o PR para o `development` e junta se estiver tudo certo. Nenhum agente junta ao `main`: isso é só do responsável.
5. Use paralelo só entre specs independentes.

- O trabalho acontece no `development`, com um branch `spec/NNN` por funcionalidade. O `main` só recebe uma fase inteira, depois do ok do responsável.
- Siga as fases do `INTENT.md`, uma por vez. Exceção: a fase 1 (servidor) e a fase 2 (terminal) andam juntas, por decisão do responsável. Mostre funcionando antes de passar para a próxima.
- Se uma regra mudar, atualize o documento no mesmo commit.
- Só diga que algo funciona depois de rodar. Se não testou no TV Box, diga isso.

## Desenvolvimento guiado por testes (TDD)

Toda regra de negócio, rota da API e permissão nasce de um teste. Quem escreve o teste não escreve o código:

1. O `testador` escreve os testes a partir do spec e vê falharem pelo motivo certo.
2. O `codificador` escreve o mínimo de código para passar, sem tocar nos testes.
3. Com todos os testes passando, ele melhora o código.

- Comece pela importação, pela sincronização, pelo registro e por desfazer e pela data ao ligar. São as que causam perda ou erro de dado.
- Defeito encontrado: primeiro um teste que o reproduz, depois a correção.
- Nunca apague, pule ou enfraqueça um teste para ele passar. Se o teste estiver errado, explique e pergunte.
- Teste o comportamento, não a implementação. Use banco de verdade: PostgreSQL no servidor e SQLite no terminal.
- Aparência, HTML e CSS não precisam de teste antes. Confira abrindo a tela e comparando com as imagens em `docs/`.
- Ferramentas: `pytest`, e `pytest-django` no servidor.

## Comandos

Preparar, uma vez, dentro de `servidor/` (Python 3.12+) e de `terminal/` (Python 3.11+):

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

PostgreSQL para os testes do servidor:

```bash
docker run -d --name refeitorio-teste -e POSTGRES_USER=refeitorio -e POSTGRES_PASSWORD=teste -e POSTGRES_DB=refeitorio -p 127.0.0.1:5432:5432 postgres:17
```

Testes do servidor, dentro de `servidor/`:

```bash
BANCO_SENHA=teste .venv/bin/pytest
```

Testes do terminal, dentro de `terminal/`:

```bash
.venv/bin/pytest
```

Subir o terminal, dentro de `terminal/`, só em `http://127.0.0.1:8000` (confira em `/saude/`):

```bash
.venv/bin/python -m refeitorio_terminal
```

`TERMINAL_BANCO` e `TERMINAL_PORTA` vêm do ambiente; o arquivo `.env` não é lido sozinho.

Encher o banco do terminal com dados fictícios, dentro de `terminal/`, só para desenvolvimento (nunca no TV Box em uso); recusa banco com aluno real:

```bash
.venv/bin/python -m refeitorio_terminal.ficticios
```

Roteiro de ponta a ponta, na raiz, com o Docker no ar e o `.venv` do terminal pronto. Sobe servidor e dois terminais só dele, com dados fictícios, e apaga tudo no fim. Nunca rode na VPS nem no TV Box:

```bash
terminal/.venv/bin/pytest testes-integrados
```

Gerar dados fictícios, dentro de `servidor/`, só no desenvolvimento (`DEPURAR=1`) e com o banco no ar; rodar de novo só cria o que falta:

```bash
export DEPURAR=1 BANCO_SENHA=teste
.venv/bin/python manage.py migrate
.venv/bin/python manage.py gerar_dados_ficticios
```

Subir o servidor (Django, PostgreSQL e Caddy), dentro de `servidor/`. Na primeira vez, copie o exemplo e preencha `CHAVE_SECRETA` e `BANCO_SENHA`:

```bash
cp .env.exemplo .env
docker compose up -d --build
```

Confira em `http://localhost/saude/`; se a porta 80 estiver ocupada, mude `PORTA_HTTP` no `.env`. `docker compose down` para tudo e mantém os dados; com `-v`, apaga o banco.
