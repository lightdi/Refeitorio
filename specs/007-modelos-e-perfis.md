# 007: modelos e perfis da fase 1

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** fase 0
- **Pode ser paralelo com:** 012

## Objetivo

Todas as migrações da fase 1 ficam aqui: a senha provisória, o histórico de importações e os dois perfis.

## Contrato

- `Usuario.deve_trocar_senha`: verdadeiro ou falso, padrão falso. O teste do 002 que exige usuário sem campo extra muda junto, pelo testador, para aceitar só este campo.
- O nome completo da pessoa fica em `first_name`.
- `cadastros.models.Importacao(turma, modelo, usuario, quando, totais)`: `modelo` é a chave do modelo da planilha, `quando` é preenchido sozinho e `totais` é um JSON só com números, cuidado por quem grava (spec 013). Turma e usuário com `PROTECT`.
- Grupos criados por migração: `Cardápio` e `Alunos`.
- `contas.perfis`: `CARDAPIO`, `ALUNOS`, `tem_perfil(usuario, *perfis)` e o decorador `exige_perfil(*perfis)`. Com mais de um perfil, basta ter um. O superusuário ativo passa sempre. Usuário inativo, nunca.
- `exige_perfil`: sem login, redireciona para `/entrar/?next=...`; com login e sem perfil, 403. Sem argumentos, só o superusuário passa.

## Critérios de aceite

- **CA-01:** Dado o banco migrado, então existem os grupos `Cardápio` e `Alunos`, uma vez cada.
- **CA-02:** Dado um usuário novo, então `deve_trocar_senha` é falso.
- **CA-03:** Dado um usuário com os dois grupos, então `tem_perfil` é verdadeiro para cada um.
- **CA-04:** Dado um usuário sem grupo, então `tem_perfil` é falso; superusuário, verdadeiro; superusuário inativo, falso.
- **CA-05:** Dada uma view com `exige_perfil(ALUNOS)`, então: anônimo vai para `/entrar/`, perfil Cardápio recebe 403, perfil Alunos e superusuário entram.
- **CA-06:** Dada uma view com `exige_perfil()`, então só o superusuário entra.
- **CA-07:** Dada uma importação gravada, quando apago a turma ou o usuário, então o banco recusa.

## Arquivos

- Criar: `servidor/contas/perfis.py`, migrações, testes
- Alterar: `servidor/contas/models.py`, `servidor/cadastros/models.py`, `servidor/contas/tests/test_usuario.py` (só o teste citado), `servidor/config/settings.py` (`LOGIN_URL`)

## Fora deste spec

- Telas.

## Dúvidas

Nenhuma.
