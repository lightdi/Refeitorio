# 030: cardápio da semana

- **Fase:** 3
- **Situação:** Rascunho
- **Depende de:** 029
- **Pode ser paralelo com:** 023, 025, 026, 027

## Objetivo

O perfil Cardápio monta café, almoço e janta de cada dia, como em `2-cardapio.png`.

## Contrato

- Rota `/cardapio/`, com semana e refeição no endereço. Abre na semana atual, no almoço.
- Mostra de segunda a sexta. Sábado e domingo aparecem só se já houver cardápio ou por um botão.
- Editar um dia: itens em ordem, com incluir, tirar, subir e descer, e a foto, que é opcional. Pede ao menos um item. Funciona com pouco JavaScript próprio, sem biblioteca.
- "Copiar esta semana" copia para a semana seguinte a refeição aberta, só nos dias vazios, e diz quais já estavam preenchidos.
- Dia passado pode ser corrigido, com aviso, porque o relatório usa o que foi servido.

## Critérios de aceite

- **CA-01:** Dado um dia sem cardápio, quando salvo itens e foto, então aparecem na ordem escolhida.
- **CA-02:** Dada a semana seguinte com a quarta preenchida, quando copio, então a quarta não muda e os outros dias são copiados.
- **CA-03:** Dado um item ou uma foto inativa em cardápio antigo, então o cardápio continua mostrando.
- **CA-04:** Dadas duas pessoas editando o mesmo dia, então a segunda é avisada e não apaga a mudança da primeira.
- **CA-05:** Dado o perfil Alunos, então 403 por GET e POST.
- **CA-06:** (conferido à mão) A tela segue `2-cardapio.png`.

## Arquivos

- Criar: telas, templates, JavaScript e testes em `servidor/cardapios/`
- Alterar: `servidor/cardapios/services.py`, `servidor/config/urls.py`, `servidor/contas/menu.py`, `servidor/static/estilo.css`

## Fora deste spec

- Relatório de cardápio e adesão (fase 4).

## Dúvidas

Nenhuma.
