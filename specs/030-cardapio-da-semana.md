# 030: cardápio da semana

- **Fase:** 3
- **Situação:** Aprovado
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
- **Endereços:** `GET /cardapio/?semana=AAAA-MM-DD&refeicao=almoco&dia=AAAA-MM-DD`. Qualquer dia da semana serve, e valor inválido cai na semana atual ou no almoço. `dia` abre a edição abaixo da semana, como na imagem.
- `POST /cardapio/<data>/<refeicao>/` salva, com `itens` repetido, na ordem escolhida, `foto` (vazia ou o id) e `versao`, o `alterado_em` que a pessoa viu, vazio se o dia não tinha cardápio. `versao` diferente da atual recusa, mostra o que está gravado e mantém o que foi digitado.
- `POST /cardapio/<data>/<refeicao>/excluir/`, com `versao`: apaga o cardápio do dia, para feriado ou engano. A tela pede confirmação.
- `POST /cardapio/copiar/`, com `semana` e `refeicao`. Copia os dias mostrados, com sábado e domingo se tiverem cardápio. Não leva item nem foto inativos, diz quais ficaram de fora e pula o dia que ficar sem item.
- Item ou foto inativos continuam no cardápio que já os tem, e podem ser salvos de novo nele, mas não entram em outro. Item repetido é recusado.
- "Cardápio" vira o item do menu, e a tela tem links para itens e fotos, que saem do menu.
- Depois do aviso de conflito, o formulário já traz a versão atual, e salvar de novo grava por cima, porque a pessoa viu o que mudou. `versao` ausente vale como vazia.
- Depois de copiar, a tela mostra a semana seguinte. `dia` fora da `semana` pedida é ignorado. Copiar com `semana` ou `refeicao` inválida não copia nada.

## Critérios de aceite

- **CA-01:** Dado um dia sem cardápio, quando salvo itens e foto, então aparecem na ordem escolhida.
- **CA-02:** Dada a semana seguinte com a quarta preenchida, quando copio, então a quarta não muda e os outros dias são copiados.
- **CA-03:** Dado um item ou uma foto inativa em cardápio antigo, então o cardápio continua mostrando.
- **CA-04:** Dadas duas pessoas editando o mesmo dia, então a segunda é avisada e não apaga a mudança da primeira.
- **CA-05:** Dado o perfil Alunos, então 403 por GET e POST.
- **CA-06:** Dado um cardápio excluído, então some da semana, e os itens e a foto continuam cadastrados.
- **CA-07:** (conferido à mão) A tela segue `2-cardapio.png`.

## Arquivos

- Criar: telas, templates, JavaScript e testes em `servidor/cardapios/`
- Alterar: `servidor/cardapios/services.py`, `servidor/config/urls.py`, `servidor/contas/menu.py`, `servidor/static/estilo.css`

## Fora deste spec

- Relatório de cardápio e adesão (fase 4).

## Dúvidas

Nenhuma.
