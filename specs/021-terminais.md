# 021: cadastro de terminais e token

- **Fase:** 3
- **Situação:** Aprovado
- **Depende de:** 020
- **Pode ser paralelo com:** 024

## Objetivo

O superusuário cadastra os terminais e gera o token de cada um. Sem ele, nenhum aparelho sincroniza.

## Contrato

- Rotas `/terminais/`, `/terminais/novo/` e `/terminais/<id>/`, só para o superusuário, com item no menu.
- O token tem ao menos 256 bits, aparece uma única vez, ao ser gerado, e só o resumo SHA-256 fica no banco. Gerar outro invalida o anterior na hora. Revogar deixa o terminal sem token.
- `refeicoes.services.terminal_do_token(token)`: devolve o terminal ativo ou `None`.
- Gerar e revogar são POST em `/terminais/<id>/gerar-token/` e `/terminais/<id>/revogar-token/`. O token aparece na própria resposta, com `Cache-Control: no-store`, e não passa por sessão, mensagem nem endereço.
- Com token existente, gerar outro e revogar pedem confirmação na tela, sem JavaScript: o primeiro clique só mostra o aviso, com o nome do terminal, de que ele fica sem sincronizar até receber o token novo no `.env`; o segundo envia. Gerar o primeiro token não pede confirmação.
- Inativar não apaga o token, mas ele deixa de valer até reativar. Terminal inativo não gera token: a tela diz para ativar antes. Terminal não é apagado.
- Terminal novo só escolhe refeitório ativo; na edição, o atual continua na lista mesmo inativo.
- A regra do refeitório ativo vale no serviço, que confere de novo na hora de gravar, e não só no formulário.
- `cadastros.services.limpar_nome` passa a juntar os acentos (NFC): "Fila Área" digitado de dois jeitos é o mesmo nome em todos os cadastros. Ainda não há dado real gravado.
- A lista mostra refeitório, situação, última sincronização e recusados. Terminal ativo e com token, sem sincronizar há mais de 24 horas ou que nunca sincronizou, aparece como "Sem contato".

## Critérios de aceite

- **CA-01:** Dado um terminal novo, quando gero o token, então ele aparece uma vez e não aparece de novo ao recarregar.
- **CA-02:** Dado um token gerado, então ele não está no banco nem no log, só o resumo.
- **CA-03:** Dado um token trocado, revogado, vazio ou de terminal inativo, então `terminal_do_token` devolve `None`.
- **CA-04:** Dados os perfis Cardápio e Alunos, então qualquer rota responde 403, por GET e POST.
- **CA-05:** Dado um terminal com registro, quando troco o refeitório dele, então os registros antigos continuam no refeitório de antes.
- **CA-06:** (conferido à mão) As telas seguem `9-usuarios.png`.

## Arquivos

- Criar: serviços, telas e testes em `servidor/refeicoes/`; templates em `servidor/templates/refeicoes/`
- Alterar: `servidor/config/urls.py`, `servidor/contas/menu.py`, `servidor/cadastros/services.py` (`limpar_nome` e os nomes de `gravar` e `travar`)

## Fora deste spec

- Recebimento dos registros (022).

## Dúvidas

Nenhuma.
