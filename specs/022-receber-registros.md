# 022: API que recebe os registros

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 021
- **Pode ser paralelo com:** 024, 025, 029

## Objetivo

O servidor recebe os almoços de cada terminal, sem duplicar nem perder. Atende aos critérios de pronto 2 e 7.

## Contrato

- `GET /api/v1/hora`: `{"agora": ...}`. `POST /api/v1/sincronizar`: formato em `docs/regras-e-dados.md`, com `versao_dados` e `dados` nulos até o 023. As duas exigem o token e respondem 401 sem ele, sempre em JSON e sem sessão nem CSRF.
- Até 500 registros por chamada; acima disso, 413. JSON fora do formato dá 400 e não grava nada.
- Cada registro é avaliado sozinho: um recusado não impede os outros. Recusa com motivo: matrícula desconhecida, turma desconhecida, valor inválido, `data` diferente do dia de `registrado_em` em Fortaleza, ou `id` já usado por outro aluno, data, refeição ou tipo.
- Aluno inativo ou que mudou de turma é aceito, e vale a turma enviada.
- Mesmo aluno, data, refeição e tipo: vale o maior `registrado_em`, com o refeitório e o terminal dele. Se for igual, nada muda. Os dois `id` são aceitos.
- Com `data_incerta`, ou com `registrado_em` mais de 5 minutos à frente da hora do servidor, vai para `RegistroIncerto`.
- `versao_dados` e `dados` vêm nulos na resposta até o 023, e `agora` é a hora do servidor com fuso.
- Os registros são gravados em ordem fixa, pela chave única, para dois envios simultâneos não travarem um ao outro. Se ainda assim o banco recusar por disputa, o servidor repete sozinho.
- O mesmo aluno, data, refeição e tipo pode aparecer duas vezes no lote: vale a mesma regra do mais recente.
- `recebido_em` muda junto com o registro. `id` de um registro mais antigo que o gravado também é aceito e não fica guardado.
- Aceita só `Content-Type` JSON, corpo de até 1 MB e `registrado_em` com fuso.
- **`id` que já está em `RegistroIncerto`,** com o mesmo aluno, refeição e tipo, mesmo que a data mude:
  - com a mesma data e hora do guardado: aceito e nada muda, mesmo já resolvido e mesmo que a hora já não esteja no futuro;
  - ainda sem solução e chega certo, com outra data ou hora, maior ou menor: vai para `Registro` e sai de `RegistroIncerto`, na mesma transação. A hora corrigida costuma ser menor que a errada;
  - ainda sem solução e chega incerto: atualiza o guardado se for mais novo; senão, aceito e nada muda;
  - já resolvido e chega certo com outra data ou hora, ou chega incerto mais novo: recusado, com o motivo `registro incerto ja resolvido`. Incerto mais antigo é aceito e nada muda.
- **`id` que já está em `Registro` e volta incerto, com a mesma chave:** com a mesma hora, é aceito e nada muda. Com outra, vai para `RegistroIncerto`, e o 028 decide.
- `id` ausente ou que não é UUID recusa só aquele registro. Endereços sem barra no fim. `Content-Type` errado dá 415.
- **Motivos:** `matricula desconhecida`, `turma desconhecida`, `valor invalido`, `data diferente do dia do registro`, `id ja usado`, `registro incerto ja resolvido`.
- Nenhum nome, matrícula ou token vai para log em produção (`DEPURAR=0`).
- **Token conferido de novo depois da trava do terminal:** se ele foi revogado, trocado ou o terminal inativado durante o envio, responde 401 e nada é gravado. O refeitório que vale é o do terminal já travado.
- **`id` que está em `Registro` e também como incerto,** e depois chega com data certa em outro dia: é recusado com `id ja usado`. Nada se perde, porque os dois continuam guardados, e o incerto se resolve no 028.

## Critérios de aceite

- **CA-01:** Dado um envio repetido, quando chega de novo, então os mesmos `id` voltam em `aceitos` e nada se duplica.
- **CA-02:** Dados dois envios simultâneos com os mesmos registros, em ordens diferentes, então os dois respondem 200 e há um registro de cada.
- **CA-03:** Dado um registro mais antigo que o gravado, então é aceito e o gravado não muda, inclusive entre "Almoçar" e "Desfazer".
- **CA-04:** Dado o mesmo aluno nos dois refeitórios no mesmo dia, então conta uma vez, no do registro mais recente.
- **CA-05:** Dado um registro inválido entre válidos, então os válidos são gravados e o inválido volta com o motivo.
- **CA-06:** Dado um registro com data incerta ou no futuro, então fica fora de `Registro`.
- **CA-07:** Dado um token ausente, errado ou revogado, então 401 e nada é gravado.
- **CA-08:** Dada uma sincronização, então `ultima_sincronizacao` e `recusados` do terminal são atualizados.

## Arquivos

- Criar: `servidor/refeicoes/api.py` e testes
- Alterar: `servidor/refeicoes/services.py`, `servidor/config/urls.py`

## Fora deste spec

- Pacote de dados e fotos (023). Tela da data incerta (028).

## Dúvidas

Nenhuma.
