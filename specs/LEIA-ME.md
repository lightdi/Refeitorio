# Do intent ao código

A sessão principal do Claude Code coordena. Ela conversa com o responsável, escreve os specs e chama os agentes. O `testador`, o `codificador` e o `revisor` estão em `.claude/agents/`.

## 1. Questionar o intent

Antes de escrever qualquer spec de uma fase:

- Leia `CLAUDE.md`, `INTENT.md` e `docs/`.
- Procure contradição, regra faltando, caso não previsto e critério que não dá para testar.
- Pergunte ao responsável em lotes curtos, da dúvida que mais muda o projeto para a que menos muda. Em cada uma, sugira uma resposta.
- Registre as respostas no `INTENT.md` ou em `docs/`. Não siga com dúvida que afete a fase.

## 2. Escrever e dividir os specs

- Só a fase atual. Specs de fases futuras envelhecem antes de serem usados.
- Copie `_modelo.md` para `NNN-nome-curto.md`.
- Cada spec entrega um comportamento completo e pequeno, que dá para testar sozinho.
- Junte specs muito pequenos e parecidos num só, para não repetir o ciclo dos três agentes.
- Toda regra contra perda de dado, vazamento ou permissão errada vira critério de aceite. O testador não cobre o que ficou de fora.
- Desacople pelo contrato: rotas, funções, entradas e saídas ficam escritas antes, para um spec não depender do código do outro.
- Liste os arquivos que cada spec vai criar ou alterar. Dois specs que mexem no mesmo arquivo não são independentes.
- Modelos e migrações da fase vão num spec só, o primeiro.
- Mostre a lista, a ordem e o que pode ser paralelo. **Espere o ok do responsável.**

## 3. Executar cada spec

1. A sessão principal cria o branch `spec/NNN` a partir do `development`.
2. O **testador** escreve os testes, vê falharem e faz commit.
3. A sessão principal confere se cada critério de aceite tem teste e se as falhas são pelo motivo certo.
4. O **codificador** escreve o código até tudo passar e faz commit.
5. O **revisor** confere, sem confiar no relato dos outros dois:
   - roda todos os testes;
   - compara os commits e confirma que o codificador não mexeu em teste;
   - confirma que só mudaram os arquivos previstos;
   - procura defeito, dado pessoal e segredo.
6. Aprovado: o revisor abre o PR para o `development` e junta por `.claude/scripts/juntar-pr.sh`, que recusa qualquer outro destino. Reprovado: siga "Quando o revisor reprova".
7. Depois da junção, a sessão principal abre a tela, quando houver, muda a situação do spec para "Pronto" e atualiza o quadro. Ela só repete os testes se o branch não continha o `development` atual ao ser revisado.

O PR do `development` para o `main`, no fim de cada fase, é aberto só quando o responsável pedir, e só ele faz a junção.

Dois agentes nunca trabalham ao mesmo tempo no mesmo spec.

**Quantos testes:** um por critério de aceite, mais no máximo dois de limite por critério, só onde houver risco de perder dado, vazar dado ou furar permissão. Casos parecidos vão num teste parametrizado. Não se testa ferramenta de desenvolvimento, texto de tela nem o que o Django já garante.

**Quem roda os testes:** o codificador roda os do spec enquanto trabalha e a suíte completa uma vez, no fim. O revisor roda a completa, antes de ler o código. A completa roda por `.claude/scripts/testar.sh servidor` ou `terminal`, em 4 partes e em cerca de um minuto.

**Modelo:** o codificador usa Sonnet. O teste, nos specs 032 a 034, foi aprovado, e o balanço está em `docs/estado.md`. Se as reprovações aumentarem, volta para `inherit`. O testador e o revisor ficam em `inherit`.

**Relatórios:** no máximo 15 linhas, sem contar a lista de defeitos do revisor. A tabela de critérios vai só no corpo do PR.

Se o codificador contestar um teste, a sessão principal decide pelo spec. Teste errado volta para o testador. Spec errado volta para o responsável. Depois de três idas e vindas no mesmo spec, pare e pergunte.

Spec só de estrutura, sem regra de negócio, também não passa pelo testador. A sessão principal confere rodando.

Spec só de aparência não passa pelo testador. O codificador compara a tela com as imagens de `docs/`.

### Quando o revisor reprova

1. O revisor confere tudo antes de devolver, e a sessão principal junta todos os defeitos numa rodada só.
2. Um testador novo escreve os testes que reproduzem os defeitos.
3. Um codificador novo corrige.
4. Um revisor novo confere.

### Agente que já entregou não é retomado

Para qualquer correção, abra um agente novo. Ele recebe só o caminho do spec, a pasta, a lista de defeitos e os arquivos afetados.

## 4. Quando usar paralelo

Só quando os specs não dependem um do outro, não têm arquivo em comum e não criam migração. São duas filas ao mesmo tempo, uma do servidor e uma do terminal. Dentro de cada fila, só ande em paralelo com spec sem arquivo em comum.

- Cada spec ganha uma cópia de trabalho: `git worktree add .worktrees/NNN -b spec/NNN development`.
- Passe ao agente o caminho completo da cópia. Ele trabalha só ali.
- Cada cópia usa um banco de teste com nome próprio, definido por variável de ambiente.
- Não use `isolation: worktree` nos agentes. Essa cópia nasce do branch padrão, e o codificador não veria os testes do testador.
- No máximo dois agentes rodando testes ao mesmo tempo. Com mais, um atrasa o outro.
- Junte ao `development` um de cada vez. Os branches que ainda faltam trazem o `development` novo antes da revisão.

Bons candidatos: terminal e servidor, depois que o contrato da API estiver aprovado, e relatórios diferentes.

## 5. Sessão e quadro

- Uma sessão por fase, e troca de sessão a cada 3 ou 4 specs. Em cada troca, grave as decisões e as pendências em `docs/estado.md` e encerre a sessão. A próxima começa por esse arquivo.
- Atualize o quadro só no fim de cada spec.
