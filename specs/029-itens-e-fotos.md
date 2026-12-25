# 029: itens e fotos do cardápio

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 020
- **Pode ser paralelo com:** 022, 023, 024, 025

## Objetivo

O perfil Cardápio cadastra os itens e envia as fotos usadas nos cardápios. Atende ao critério de pronto 8.

## Contrato

- Rotas `/cardapio/itens/` e `/cardapio/fotos/`, para o perfil Cardápio e o superusuário.
- Item: nome, se é principal e se está ativo. Não é apagado; inativo some das listas de escolha.
- Foto: descrição e arquivo JPEG, PNG ou WebP de até 10 MB e 40 megapixels. É reduzida para até 800 px de largura, regravada em JPEG sem os metadados, que podem trazer o local, e o original é descartado.
- O arquivo é conferido pelo conteúdo, não pelo nome. Mesma imagem enviada de novo aproveita a que existe.
- As fotos ficam num volume próprio do Docker, fora dos arquivos estáticos, e só aparecem para quem está logado.
- **Rotas:** `/cardapio/itens/`, `novo/` e `<id>/`; `/cardapio/fotos/`, `nova/` e `<id>/` (descrição e ativo); `/cardapio/fotos/arquivo/<resumo>.jpg`, com `nosniff`, para qualquer pessoa logada.
- **Arquivo:** em `PASTA_FOTOS`, com o nome `<resumo>.jpg`, em que `resumo` é o SHA-256 do JPEG gravado. É gravado por inteiro antes de valer, e o provisório fica na mesma pasta.
- Foto repetida que estava inativa volta a ficar ativa, sem mudar a descrição. Se o arquivo dela sumiu, é gravado de novo.
- Foto menor não é aumentada. Transparência vira fundo branco. As cores são convertidas para sRGB antes de tirar o perfil, para a foto de celular não desbotar. Foto não é apagada, só inativada.
- Se o sistema matar a leitura por memória ou tempo, a mensagem diz que a foto é pesada demais, e não que está corrompida.
- O nome do item em NFC e em NFD é o mesmo.

## Critérios de aceite

- **CA-01:** Dada uma foto de 4000 px com localização, então a gravada tem até 800 px e nenhum metadado, na orientação certa.
- **CA-02:** Dado um arquivo que não é imagem, corrompido ou grande demais, então é recusado com mensagem clara, sem erro 500 nem uso exagerado de memória.
- **CA-03:** Dado um item repetido em outra caixa, então é recusado com mensagem.
- **CA-04:** Dado o perfil Alunos, então 403 por GET e POST.
- **CA-05:** Dado o contêiner recriado, então as fotos continuam lá.

## Arquivos

- Criar: telas, serviços, templates e testes em `servidor/cardapios/`
- Alterar: `servidor/config/`, `servidor/contas/menu.py`, `servidor/compose.yaml`, `servidor/Dockerfile`, `servidor/requirements.txt` (Pillow, já previsto na stack)

## Fora deste spec

- Cardápio da semana (030).

## Dúvidas

Nenhuma.
