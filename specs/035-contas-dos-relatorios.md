# 035: servidor: contas dos relatórios

- **Fase:** 4
- **Situação:** Aprovado
- **Depende de:** nenhum
- **Pode ser paralelo com:** nenhum

## Objetivo

Todos os números da fase 4 saem de um lugar só, já conferidos por teste, antes de existir tela. Atende o critério de pronto 9 do `INTENT.md`.

## Contrato

Regras das contas: "Relatórios", em `docs/regras-e-dados.md`. Aplicação nova `relatorios`, sem modelo nem migração.

- `relatorios.services.Filtro(inicio, fim, refeicao, refeitorio=None, curso=None, turma=None)`: datas inclusivas. Fim antes do início, ou período acima de 366 dias, gera `RegraDeCadastro`.
- `resumo(filtro)`: refeições, dias com refeição, média por dia, adesão e média por aluno que comeu.
- `por_dia(filtro)`, `por_semana(filtro)`, `por_mes(filtro)`: total de cada um. A semana vai de segunda a domingo.
- `por_dia_da_semana(filtro)`: média por dia com refeição.
- `por_refeitorio(filtro)`: total, participação e os cursos que comem em cada um. `por_curso(filtro)`: total e participação.
- `por_turma(filtro)`: adesão. Com filtro de refeitório, a adesão é `None`, aqui e no `resumo`. Turma sem aluno ativo não aparece.
- `por_item_principal(filtro)`: média e quantidade de dias. Um dia com dois principais conta nos dois.
- `por_horario(filtro)`: a cada 10 minutos, no fuso de Fortaleza, em média por dia com refeição.
- `quase_nunca(filtro)`: alunos ativos com menos de `RELATORIO_LIMITE_QUASE_NUNCA` (variável de ambiente, padrão 20) por cento dos dias. Inclui quem nunca comeu. Conta as refeições em qualquer refeitório e turma; curso e turma filtram pela turma atual, e o filtro de refeitório não muda a lista.
- `quem_comeu(data, refeicao, refeitorio=None, turma=None)`: aluno, turma do dia, refeitório e hora, em ordem de nome.
- O formato do retorno está no topo de `servidor/relatorios/tests/test_contas_dos_relatorios.py`. Dia, semana, mês ou faixa sem refeição não vem na lista: a tela preenche os vazios.
- Sem refeição no período, nada divide por zero: listas vazias, totais zero e médias `None`.
- Cada função faz um número fixo de consultas, que não cresce com os dados.
- **Dados fictícios:** `gerar_dados_ficticios` passa a criar também almoços de 30 dias úteis até ontem, com horas entre 11h e 13h, nos dois refeitórios, com terminais fictícios próprios. Só para alunos `FICT...`, só nos dias sem registro, e nunca para hoje.

## Critérios de aceite

- **CA-01:** Dada uma turma pequena com almoços contados à mão, então cada função devolve os números esperados, com e sem cada filtro.
- **CA-02:** Dado registro desfeito, de intenção, de outra refeição ou sem data certa, então ele não entra em nenhuma conta.
- **CA-03:** Dado um aluno que mudou de turma, então o almoço antigo conta na turma daquele dia, e o aluno conta como ativo só na turma atual.
- **CA-04:** Dado um período sem refeição, então nenhuma função dá erro.
- **CA-05:** Dado um almoço perto da meia-noite, ou no último minuto de um intervalo, então dia e horário seguem o fuso de Fortaleza.
- **CA-06:** Dado um período inválido, então é recusado com mensagem.
- **CA-07:** Dado um banco com aluno que não é fictício, então os dados fictícios não criam almoço para ele.

## Arquivos

- Criar: `servidor/relatorios/` (`services.py`, testes)
- Alterar: `servidor/config/settings.py`, `servidor/.env.exemplo`, `servidor/compose.yaml`, `servidor/cadastros/services.py`

## Fora deste spec

- Telas e exportação: specs 036 a 038.

## Dúvidas

Nenhuma.
