# Intent: controle de refeições do Refeitório Estudantil

## Problema

O campus oferece almoço, mas não tem um registro confiável de quantos alunos comem, de quais cursos e em quais dias. Sem isso, não dá para mostrar o volume de refeições nem planejar a quantidade de comida.

## Objetivo

Registrar cada aluno na fila, antes de pegar o prato, em poucos toques, e transformar esses registros em relatórios para a gestão e para a nutricionista.

O registro não dá benefício nem bloqueia ninguém. Por isso o aluno não faz login, e um colega marcar pelo outro não é tratado como problema.

## Quem usa

| Quem | O que faz |
|---|---|
| Aluno | Marca que vai almoçar, no terminal da fila |
| Perfil Cardápio (provavelmente a nutricionista) | Cadastra itens, fotos e cardápios |
| Perfil Alunos (setor pedagógico ou administrativo) | Cadastra cursos e turmas, importa planilhas |
| Superusuário | Criado na instalação. Cadastra os outros usuários e os terminais |

## Dois refeitórios

O campus tem dois refeitórios, a 17 km um do outro: **Sede** e **São Gonçalo**. Cada um tem um terminal.

- Qualquer aluno pode comer em qualquer um dos dois, seja do integrado ou do superior.
- Por isso, os dois terminais mostram todos os cursos e turmas.
- O refeitório do registro é o do terminal usado, não o do curso.
- O cardápio é o mesmo nos dois.
- Pela distância, ninguém come nos dois no mesmo dia. Os terminais não trocam registros entre si. Se aparecer um registro em cada um, por engano, vale o mais recente e a refeição conta uma vez só.
- Os relatórios mostram os dois juntos ou cada um separado.

## Escopo desta versão

### Tela do aluno

- Visual aprovado em `docs/tela-aluno/`: barra verde "Refeitório Estudantil", escolha de curso e de turma, lista à esquerda, barra de rolagem com botões e cardápio do dia fixo à direita.
- A tela abre no último curso e na última turma usados.
- Cada aluno aparece com nome, os 4 últimos dígitos da matrícula e o botão "Almoçar". Não há botão "Não": quem não vai comer não está na fila.
- "Almoçar" e "Desfazer" abrem uma confirmação com o nome bem grande. Ela fecha sozinha depois de 10 segundos, sem gravar nada.
- Depois de confirmar, aparece "Registrado", a turma continua a mesma e a lista volta para o topo.
- Quem já registrou desce para o fim da lista, apagado, com o botão "Desfazer". Quem desfaz volta a ficar pendente.
- A refeição em vigor aparece bem visível. Por enquanto é sempre almoço, o dia todo.
- Dia sem cardápio mostra "Cardápio não cadastrado" e o registro continua funcionando.

### Data e hora ao ligar

Toda vez que o TV Box liga, a data e a hora são conferidas antes de a tela do aluno abrir.

1. O terminal tenta falar com o servidor por até 30 segundos.
2. **Com internet:** acerta o relógio pelo servidor e abre a tela do aluno, sem perguntar nada.
3. **Sem internet:** mostra a data e a hora do aparelho, bem grandes, como em "Hoje é quinta-feira, 24 de dezembro, 10:40?". Há dois botões: "Está certo" e "Ajustar".
4. **Data com certeza errada:** se ela for anterior ao último registro salvo ou à última sincronização, "Está certo" não aparece. Só resta ajustar.
5. "Ajustar" abre botões grandes de mais e de menos para dia, mês, ano, hora e minuto. Tudo por toque ou mouse, sem teclado. Uma data anterior ao último registro pede uma segunda confirmação, que diz até que dia o terminal já foi usado. Assim, uma data adiantada confirmada por engano tem conserto.
6. Se a internet voltar durante essa etapa, o terminal acerta a hora sozinho e abre a tela do aluno.
7. Enquanto a data não for confirmada, nenhum aluno registra.
8. O ajuste só existe ao ligar. O aluno não chega a ele pela tela da fila.
9. Se a internet voltar depois e a hora do servidor for diferente, o terminal acerta o relógio e corrige os registros feitos desde que ligou. Para isso, cada registro guarda há quanto tempo o aparelho estava ligado, o que funciona mesmo se o sistema acertar o relógio antes.
10. Almoços gravados com a data errada, corrigida só depois de desligar, vão ao servidor separados e fora dos relatórios. Alguém do perfil Alunos informa o dia certo, e aí eles contam.

Para implementar: o Flask não muda a hora sozinho. Ele chama um script próprio, liberado no `sudo` só para esse fim, que valida a data e usa o `timedatectl`. O ajuste manual exige desligar a sincronização automática de hora antes e religar depois.

### Área administrativa

- Telas de referência em `docs/administrativo/`.
- Cadastro de refeitórios, cursos, turmas, usuários e terminais.
- Importação de alunos por planilha, uma por turma, com escolha do modelo da planilha e prévia antes de gravar.
- Cadastro de cardápio para café, almoço e janta, escolhendo uma foto existente ou enviando uma nova.
- Relatórios com gráficos e exportação para Excel.

### Sincronização

- Uma rotina única roda ao ligar o TV Box e depois a cada 5 minutos. Ela envia os registros pendentes e baixa alunos, turmas, cardápios e fotos.

## Fora do escopo agora

- **Intenção de almoço.** Uma segunda tela, na chegada, onde o aluno diz que vai almoçar, para comparar com quem almoçou de fato. Depende de máquinas em mais de um bloco. O modelo já prevê o campo `tipo`.
- **Backup local.** Um serviço simples em outra máquina da rede interna. Por enquanto existe só a configuração em cada terminal: endereço e se está habilitado. Detalhes em `docs/regras-e-dados.md`.
- Troca automática entre café, almoço e janta por horário.
- Custo das refeições.
- Previsão automática de refeições. Primeiro é preciso ter histórico.
- Integração direta com o SUAP.
- Servidores, terceirizados e visitantes: não comem no refeitório. Só alunos.
- Qualquer uso por celular.

## Critérios de pronto

1. Com a turma já escolhida e o nome visível, o aluno registra em 2 toques. Com troca de turma, em até 6, sem contar a rolagem.
2. Com o cabo de rede desligado, 35 alunos registram sem erro. Ao religar, todos chegam à VPS uma vez só.
3. Puxar o TV Box da tomada logo depois do aviso "Registrado" não perde o registro.
4. O TV Box liga e abre a tela do aluno sozinho, sem teclado.
5. Importar a mesma planilha duas vezes não muda nada na segunda vez.
6. A turma é a escolhida na tela. Se o modelo da planilha trouxer a turma e ela for diferente, a importação é recusada, com mensagem clara.
7. Aluno que sai da turma some do terminal e continua no histórico.
8. O perfil Cardápio não consegue importar alunos, e o perfil Alunos não consegue mudar cardápio, nem digitando o endereço direto.
9. Os números dos relatórios batem com uma contagem manual feita sobre dados de teste.
10. Ligado sem internet, o terminal só libera a tela do aluno depois que alguém confirma ou ajusta a data, sem usar teclado.

## Fases

| Fase | Entrega | Como validar |
|---|---|---|
| 0. Base (concluída) | Estrutura das duas aplicações, Docker Compose, testes, dados fictícios | Os dois projetos sobem e os testes passam |
| 1. Alunos | Usuários, cursos, turmas e importação com prévia | Importar uma planilha real do SUAP, fora do Git |
| 2. Terminal | Tela do aluno gravando no SQLite, com dados fictícios | Rodar no TV Box de verdade, com mouse |
| 3. Sincronização | API, rotina de envio e recebimento, cardápio e fotos | Teste sem rede e teste da tomada |
| 4. Relatórios | Gráficos e exportação | Conferir os números à mão |
| 5. Piloto | VPS com HTTPS e backup, quiosque automático | Uma semana de uso com uma turma |

O TV Box entra cedo, na fase 2, porque é o maior risco técnico do projeto.

## Riscos

- **Relógio do TV Box.** Muitos modelos não têm relógio com bateria e podem ligar com a data errada. O comportamento está em "Data e hora ao ligar".
- **Fila.** O almoço vai das 11h até umas 13h ou 14h, segundo o responsável, sem confirmação. O número de almoços por dia ainda não é conhecido. Um terminal por refeitório deve bastar na média, mas o aperto é quando várias turmas são liberadas juntas. No piloto, medir quantos registros por minuto o terminal aguenta no pico. Na turma de 35, o primeiro aluno do fim da lista precisa de cerca de 6 cliques de rolagem. Medir no piloto.
- **Aluno que não registra.** O número só vale se todos passarem pelo terminal. A posição dele na fila importa tanto quanto o sistema.
- **Planilha errada.** Importar o arquivo errado pode inativar uma turma inteira. Por isso a prévia é obrigatória.

## Questões em aberto

Pergunte ao responsável antes de implementar qualquer uma destas:

1. **Respondida.** O primeiro modelo de planilha está em `docs/regras-e-dados.md`, em "Modelos de planilha". Outros virão, e a tela tem uma lista para escolher.
2. Qual é a lista completa de cursos e turmas? Já citados: Informática, Agropecuária, Agroindústria, Meio Ambiente e Educação Física.
3. Quais serão os horários exatos de café, almoço e janta? Só se sabe que o almoço vai das 11h até umas 13h ou 14h. E quantos almoços saem por dia em cada refeitório?
4. **Respondida.** Os dois perfis veem os totais. Dados por aluno, só o perfil Alunos e o superusuário.
5. Qual VPS e qual endereço serão usados?
6. Por quanto tempo guardar os registros individuais? Vale consultar o encarregado de dados do instituto.
7. **Fase 2.** Qual é o modelo do TV Box, a memória e a versão do Armbian? Suposição atual: Python 3.11 ou mais novo. Modelo informado: MXQ Pro 5G 4K, nome usado em placas com chips diferentes (RK3229, H3, H313). Falta confirmar, nos dois aparelhos, o chip, a memória e se o Armbian roda.
8. **Respondida.** Na virada do ano, importar do último ano para o primeiro. Assim quem passou de ano já saiu da turma antiga quando ela é importada, e o alerta de 30% dispara só na turma do último ano. A tela de importação traz essa orientação.
9. **Respondida para o primeiro modelo:** a matrícula vem como texto, com 12 dígitos. Conferir em cada modelo novo.
10. **Respondida.** O botão "Não" saiu. Fica só "Almoçar", com "Desfazer" para corrigir engano.
11. **Respondida.** A tela do aluno mostra só os 4 últimos dígitos da matrícula.
12. **Fase 2.** Decidido no spec 018: a data aceita vai até 120 dias depois do último registro ou da última sincronização, e voltar para antes deles pede uma segunda confirmação. Passar dos 120 dias, como depois de uma greve, também pede essa confirmação, até 5 anos à frente (spec 024).
13. **Fase 3.** Com a data muito errada, o HTTPS falha e o terminal não consegue acertar a hora pelo servidor. Decidido: o NTP do próprio sistema tenta primeiro. Se a rede do campus bloquear a porta UDP 123, alguém ajusta a data à mão uma vez, o HTTPS passa a funcionar e o servidor acerta o resto.
14. **Respondida.** A média por aluno divide por quem comeu ao menos uma vez, e não por alunos ativos, como no protótipo.
24. **Respondida.** Dia com refeição é o que tem ao menos uma refeição registrada, no refeitório filtrado, se houver.
25. **Respondida.** Há uma lista de quem almoçou em cada dia, com nome, turma, refeitório e hora, que também sai em Excel. Só o perfil Alunos e o superusuário abrem e exportam.
15. **Respondida.** O primeiro modelo não traz a turma: vale a escolhida na tela. Contra engano, bastam a prévia, que mostra quem vem de outra turma, e a segunda confirmação acima de 30% de inativos.
16. **Respondida.** Os modelos de planilha ficam no código, cada um com teste.
17. **Respondida.** Cada terminal tem na configuração o endereço do servidor e o do backup, que pode estar habilitado ou não. Assim cada refeitório pode usar uma máquina própria ou a mesma. O serviço de backup fica para depois.
18. **Fase 3.** Decidido no spec 025: além da rotina de 5 minutos, envia em segundo plano cerca de 10 segundos depois de um registro.
19. **Fase 2.** Decidido no spec 017: guardar o arquivo estragado à parte e começar um banco novo.
20. **Respondida.** Dá para incluir, corrigir o nome, trocar de turma e inativar um aluno à mão, além da planilha.
21. **Respondida.** Um usuário pode ter os dois perfis, Cardápio e Alunos.
22. **Respondida.** Quem esquece a senha pede ao superusuário, que define uma provisória. Ela é trocada no primeiro acesso.
23. **Respondida.** Cada aluno tem uma turma só, e vale a última importada. No superior, importar pelo período oficial.

## Pendências técnicas

- **Fase 1:** limpar espaços sobrando em nomes e matrículas, no cadastro e na importação. Hoje "Informática " é aceito como outro curso.
- **Antes de importar planilha real na VPS:** uma prévia abandonada deixa nome e matrícula na tabela de sessões até a pessoa voltar à importação. Falta uma limpeza periódica no servidor, a cada poucos minutos.
- **Antes da fase 5:** cerca de 1% dos estragos de um único bit passam pelo `quick_check`, e o terminal sobe com alguma função dando erro. Comparar, ao ligar, a estrutura do banco com a esperada, sem tratar banco antigo como corrompido.
- **Fim da fase 3:** colocar o servidor e o terminal no Render, para o responsável testar pelo navegador. Só com dados fictícios. A tela do aluno não tem login e o Flask só escuta em `127.0.0.1`: o ambiente de teste precisa de uma proteção de acesso própria, que não vá para o TV Box. Não substitui o teste no aparelho.
- **Fase 5:** conferir no TV Box o ajuste do relógio de verdade: versão do systemd, se existe serviço de hora automática e quanto demora o `set-ntp`. Até aqui, ele só foi testado com um substituto.
- **Fase 5:** o quiosque só pode abrir a tela depois que `/saude/` responder. Sem isso, o navegador fica preso no erro dele.
- **Fase 5:** o fuso do Armbian precisa ser `America/Fortaleza`, porque o ajuste da data usa o fuso do sistema.
- **Fase 5:** a instalação no TV Box precisa garantir o pacote `tzdata`. Sem ele, o terminal não sobe. Medir no aparelho quanto demora a conferência do banco ao ligar.
- **Antes da fase 5:** cookies seguros, HSTS e `Cache-Control: no-store` nas páginas com dados, para o botão Voltar não mostrar nada depois de sair.
- **Antes da fase 5:** prazo curto de conexão com o banco. Com ele travado, `/saude/` demora cerca de 30 segundos e devolve 500 em vez de 503.
- **Antes da fase 5:** limite de tentativas ao entrar. O sistema ficará na internet com dados de menores.
- **Antes da fase 5:** limite de tamanho de envio no Caddy, cerca de 11 MB, para uma foto ou planilha gigante nem chegar ao Django.
- **Antes da fase 5:** três fotos feitas para travar ocupam os três processos do servidor por até 15 segundos. Só o perfil Cardápio consegue enviar.
- **Fase 5:** um terminal revogado para de sincronizar, mas continua com os nomes dos alunos. Quem recolhe o aparelho precisa apagar o banco e as fotos.
- **Depois do piloto:** enviar uma foto nova a partir do cardápio leva à lista de fotos. Voltar direto ao dia evita um passo.
