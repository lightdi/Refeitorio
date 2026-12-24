# 028: almoços com a data errada

- **Fase:** 3
- **Situação:** Rascunho
- **Depende de:** 022
- **Pode ser paralelo com:** 025, 026, 027

## Objetivo

O perfil Alunos informa o dia certo dos almoços gravados com a data errada, e eles passam a contar.

## Contrato

- Rota `/almocos-sem-data/`, para o perfil Alunos e o superusuário. O item aparece no menu só quando há pendência.
- Agrupa por terminal e data errada: refeitório, data gravada, quando chegou e quantos almoços. Não mostra nomes.
- Informar o dia vale para o grupo inteiro. Não aceita dia futuro. Aluno que já tem registro naquele dia fica com o que tinha, e o incerto vira `repetido`.
- Descartar o grupo pede confirmação. Nada é apagado: fica quem decidiu, quando e o resultado.
- A mensagem final diz quantos passaram a contar e quantos eram repetidos.

## Critérios de aceite

- **CA-01:** Dado um grupo de 35, quando informo o dia, então 35 registros passam a contar nele, com a hora gravada e o refeitório do terminal.
- **CA-02:** Dado um aluno que já tem registro no dia, então não duplica nem muda.
- **CA-03:** Dadas duas pessoas resolvendo o mesmo grupo ao mesmo tempo, então só a primeira vale e a segunda é avisada.
- **CA-04:** Dado o mesmo registro incerto reenviado depois de resolvido, então nada muda.
- **CA-05:** Dado o perfil Cardápio, então 403 por GET e POST.

## Arquivos

- Criar: telas, templates e testes em `servidor/refeicoes/`
- Alterar: `servidor/refeicoes/services.py`, `servidor/config/urls.py`, `servidor/contas/menu.py`

## Fora deste spec

- Relatórios (fase 4).

## Dúvidas

Nenhuma.
