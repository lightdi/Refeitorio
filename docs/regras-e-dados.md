# Regras de negócio e dados

## Modelo do servidor

| Entidade | Campos principais | Restrição |
|---|---|---|
| Refeitorio | nome, ativo | nome único |
| Curso | nome, ativo | nome único |
| Turma | curso, nome, ordem, ativa | curso + nome único |
| Aluno | matricula (texto), nome, turma, ativo | matricula é a chave primária e única sem diferenciar maiúsculas |
| Foto | arquivo, descricao, resumo, ativo | reduzir no envio para até 800 px de largura; resumo único |
| Item | nome, principal (sim/não), ativo | nome único, sem diferenciar maiúsculas |
| Cardapio | data, refeicao, foto (opcional), itens em ordem, alterado_em | data + refeicao único; item não se repete no mesmo cardápio |
| Terminal | nome, refeitorio, resumo do token, ativo, ultima_sincronizacao, recusados | nome único, sem diferenciar maiúsculas |
| Registro | id (UUID), aluno, turma, refeitorio, data, refeicao, tipo, vai_comer, registrado_em, recebido_em, terminal | aluno + data + refeicao + tipo único |
| RegistroIncerto | os campos do Registro, com a data errada, resolvido_em, resolvido_por, resultado | resolvido quando alguém informa o dia ou descarta |
| Importacao | turma, modelo, usuario, quando, totais | não guarda a planilha |

- `refeicao`: `cafe`, `almoco` ou `janta`. A tela usa só `almoco` por enquanto.
- `tipo`: `presenca` ou `intencao`. Só `presenca` é usado agora.
- `Registro.turma` é copiada do aluno na hora do registro. Assim o histórico não muda quando ele troca de turma.
- `Registro.refeitorio` vem do terminal que fez o registro, identificado pelo token.
- `Item.principal` marca carne, frango e afins. O relatório de cardápio e adesão depende disso. Um cardápio pode ter mais de um item principal, como "Carne suína / Frango assado".
- A foto é só ilustrativa. O que importa é a lista de itens.

## Registro do aluno

- Sem registro no dia: aluno pendente, no topo da lista, em ordem alfabética.
- `vai_comer` verdadeiro: vai almoçar. Falso: registro desfeito. Quem desfez volta a ser pendente.
- Desfazer, ou registrar de novo, atualiza o mesmo registro e muda `registrado_em`. Não cria outro nem apaga, porque ele já pode ter ido para o servidor.
- Nos relatórios, desfeito conta como sem registro.

## Importação da planilha

1. O usuário escolhe o modelo da planilha, o curso, a turma e o arquivo (`.xlsx` ou `.xls`).
2. O sistema acha as colunas pelo cabeçalho do modelo escolhido, sem depender da posição, de acento ou de maiúsculas.
3. A turma é a escolhida na tela. Se o modelo trouxer a turma e ela for diferente da escolhida, a importação é recusada inteira.
4. O sistema mostra a prévia: novos, atualizados, vindos de outra turma, reativados e os que ficarão inativos.
5. Se mais de 30% da turma for ficar inativa, a prévia mostra um alerta e pede uma segunda confirmação.
6. Ao confirmar, tudo é gravado numa transação só. Se der erro, nada muda.

Regras por matrícula:

- Já existe: atualiza nome e turma, e reativa se estiver inativo.
- Não existe: cria.
- Está ativo nesta turma no banco e não veio na planilha: fica inativo.
- Repetida ou vazia na planilha: aponta a linha e recusa.

Leia a matrícula sempre como texto. O Excel pode transformar em número e perder zeros à esquerda.

### Modelos de planilha

A tela tem uma lista "Modelo da planilha". Cada modelo diz quais cabeçalhos procurar e entrega sempre a mesma coisa: matrícula, nome e, se houver, turma. O resto da importação não sabe qual modelo foi usado. Os modelos ficam no código, cada um com teste. Se faltar uma coluna obrigatória, a importação é recusada e a mensagem diz qual.

| Modelo | Formato | Colunas usadas | Colunas ignoradas | Traz a turma? |
|---|---|---|---|---|
| Relatório de e-mails (Google Classroom), o padrão | `.xls`, uma aba, cabeçalho na linha 1 | `Matricula`, `Nome` | `#`, `E-mail do Google Classroom` | Não |

No arquivo de exemplo, todas as células são texto, a matrícula tem 12 dígitos e os nomes não estão em ordem alfabética. O e-mail nunca é gravado nem mostrado.

## Sincronização

Iniciada sempre pelo terminal, com o token no cabeçalho `Authorization: Bearer`. A cada ciclo:

1. `GET /api/v1/hora` dá a hora do servidor. O terminal acerta o relógio e corrige os registros **antes** de enviar.
2. `POST /api/v1/sincronizar` envia os registros e recebe os dados.
3. `GET /api/v1/fotos/<nome>` baixa só as fotos que faltam.

Envio:

```json
{
  "versao_dados": "hash do último pacote recebido",
  "registros": [
    {
      "id": "uuid",
      "matricula": "202510008",
      "turma_id": 12,
      "data": "2027-02-10",
      "refeicao": "almoco",
      "tipo": "presenca",
      "vai_comer": true,
      "registrado_em": "2027-02-10T11:42:07-03:00",
      "data_incerta": false
    }
  ]
}
```

Resposta:

```json
{
  "agora": "2027-02-10T11:45:00-03:00",
  "aceitos": ["uuid"],
  "recusados": [{"id": "uuid", "motivo": "matricula desconhecida"}],
  "versao_dados": "hash atual",
  "dados": null
}
```

- `dados` vem vazio se a versão não mudou. Se mudou, traz o pacote inteiro: cursos, turmas, alunos ativos e cardápios de hoje até 14 dias à frente. São poucas centenas de alunos, e mandar tudo evita controlar alteração por alteração.
- O terminal troca os dados locais numa transação. Se o pacote vier incompleto, mantém o antigo.
- As fotos são baixadas à parte, só as que faltam.
- `data_incerta` marca o almoço gravado com a data errada do aparelho. O servidor o guarda à parte, fora dos relatórios, até alguém informar o dia certo.
- O servidor aceita o mesmo registro várias vezes sem duplicar. Em conflito, vale o maior `registrado_em`, e o refeitório passa a ser o desse registro.
- O terminal só marca como enviado se o registro não mudou desde o envio. Senão, perde a troca feita durante a chamada.
- Recusado fica guardado e aparece no log. Nunca é apagado em silêncio.
- Sem rede, a rotina tenta de novo no próximo ciclo. O aluno não vê erro.
- A primeira sincronização roda ao ligar. O TV Box costuma ser desligado logo após o almoço.

## Banco local do terminal

- SQLite com `journal_mode=WAL` e `synchronous=FULL`, porque alguém pode puxar da tomada.
- Guarda também o último curso e a última turma escolhidos.
- Registros já enviados podem ser apagados do terminal depois de 30 dias.

## Relógio do terminal

Veja "Data e hora ao ligar", no `INTENT.md`.

## Backup local

Fica para depois do piloto. Por enquanto existe só a configuração do terminal: `TERMINAL_BACKUP_HABILITADO` e `TERMINAL_BACKUP_URL`. Desabilitado, o terminal nunca o procura.

Protege o que ainda não chegou ao servidor quando falta internet e o TV Box estraga.

- É uma aplicação simples, em outra máquina da rede interna, nunca no TV Box. O terminal precisa alcançá-la sem internet.
- Só guarda e devolve dados: registros, alunos, turmas e cardápios. Não tem tela nem regra de negócio.
- Recebe os mesmos registros que vão para o servidor. Na comparação do mesmo aluno, data, refeição e tipo, fica o de maior `registrado_em`. Nada mais antigo substitui o mais novo.
- O terminal com banco novo ou vazio busca nele os dados e os registros que faltam, também comparando antes de gravar.
- O servidor na VPS continua sendo a fonte oficial. O backup nunca altera o servidor.
- Se o backup estiver fora do ar, o terminal funciona normalmente. O aluno nunca espera por ele.
- Guarda dado de menor de idade: exige token e segue as regras de dados pessoais do `CLAUDE.md`.
- A comparação depende da hora certa no terminal. Veja "Data e hora ao ligar", no `INTENT.md`.

## Execução do terminal

- Sem Docker. A aplicação roda direto no Armbian, num ambiente virtual do Python, com o `waitress` servindo o Flask.
- Motivos: poupa a memória e o disco que o Docker ocuparia, e facilita o acesso ao `timedatectl` e ao systemd, que o acerto do relógio usa.
- Custo: a versão do Python é a do Armbian, e cada TV Box precisa ser instalado e atualizado por script. Fixe as versões das dependências.

## Quiosque

- Serviços do systemd para o Flask e para a rotina de sincronização, com reinício automático.
- Login automático e Chromium em modo quiosque apontando para `http://localhost`.
- O Flask escuta só em `127.0.0.1`.
- Desative proteção de tela, suspensão, menu de contexto e aviso de restaurar sessão.

## Relatórios

Todos têm filtro de período, refeição, refeitório, curso e turma, gráfico, tabela e exportação para Excel.

| Relatório | Cálculo |
|---|---|
| Refeições por dia, semana e mês | Registros com `vai_comer` verdadeiro |
| Dias de maior e menor movimento | Média de refeições por dia da semana |
| Refeições por refeitório | Total e participação de cada um, e quais cursos comem em cada um |
| Refeições por curso | Total e participação de cada curso |
| Média por aluno | Refeições no período ÷ alunos que comeram ao menos uma vez |
| Adesão por turma | Refeições ÷ (alunos ativos × dias com refeição), em % |
| Alunos que quase nunca almoçam | Menos de 20% dos dias com refeição. O limite é configurável |
| Cardápio e adesão | Média de refeições nos dias de cada item principal, com a quantidade de dias |
| Horário de pico | Refeições a cada 10 minutos, pela hora do registro, em média por dia com refeição |
| Quem almoçou no dia | Nome, matrícula, turma do dia, refeitório e hora. Dado por aluno |

- **Refeição:** registro de presença com `vai_comer` verdadeiro. Os almoços sem data certa ficam de fora até alguém informar o dia.
- **Dia com refeição:** dia com ao menos uma refeição registrada, no refeitório filtrado, se houver. Feriado e recesso não entram. O filtro de curso e de turma não muda essa conta.
- **Curso e turma** são os do dia do registro. **Alunos ativos** são os de hoje, porque o sistema não guarda quantos eram em cada dia. Por isso a adesão de um período antigo, como o do ano anterior, não é confiável, e a tela avisa.
- **Quem vê:** totais, os dois perfis; dados por aluno, só o perfil Alunos e o superusuário, na tela e no Excel.
- Com o filtro de refeitório, a adesão não é calculada, porque nenhum aluno pertence a um refeitório.
- "Quase nunca almoçam" olha o aluno, não o lugar: conta as refeições dele em qualquer refeitório e em qualquer turma, sobre os dias com refeição no campus. Os filtros de curso e de turma só escolhem de quem é a lista, pela turma atual, e o de refeitório não a muda.
- No cardápio e adesão, mostre sempre o número de dias. Um prato servido duas vezes não prova preferência, e o dia da semana também influencia.
- O relatório por aluno é restrito e serve para acompanhamento, não para punição.

## Publicação

- Docker Compose com Django, PostgreSQL e Caddy, que faz o HTTPS automático e serve os arquivos estáticos. Só o servidor usa Docker.
- Backup diário do PostgreSQL, copiado para fora da VPS. Teste a restauração antes do piloto.
- O superusuário é criado na instalação, por comando, sem senha padrão no código.
