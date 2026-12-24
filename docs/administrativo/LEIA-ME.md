# Área administrativa: telas de referência

Todos os números, nomes e matrículas são fictícios. Não use nenhum deles como meta ou dado inicial.

| Imagem | Tela |
|---|---|
| `1-painel.png` | Situação do dia, avisos e terminais |
| `2-cardapio.png` | Semana, com café, almoço e janta, e edição do dia |
| `3-alunos.png` | Lista por turma, com busca |
| `4-importar.png` | Prévia da importação |
| `5-importar-recusada.png` | Planilha de turma diferente |
| `6-cursos-e-turmas.png` | Cadastro de cursos e turmas |
| `7-relatorios.png` | Relatórios, sem filtro |
| `8-relatorios-sao-goncalo.png` | Relatórios de um refeitório |
| `9-usuarios.png` | Usuários e terminais |

`prototipo-fonte.html` é a fonte do protótipo, para consultar textos, cores e medidas. Não roda sozinha, porque usa marcações da ferramenta de design (`x-dc`, `sc-for`, `sc-if`).

## Como reproduzir

- Refaça com templates do Django e Bootstrap 5. Ajuste as variáveis do Bootstrap para o verde `#186B2E` e o vermelho `#B3161B`.
- Os gráficos do protótipo são barras em HTML. Use Apache ECharts, com uma cor só, `#2E8B4A`, e o valor visível.
- O menu mostra só o que o perfil pode abrir. A permissão também é conferida no servidor.
- Café e janta usam a mesma tela do almoço.

## O que o protótipo não mostra

- Telas de entrar no sistema, de cadastrar e editar curso, turma e usuário, e de cadastrar refeitório.
- Exportar para Excel, enviar foto, trocar de semana e copiar a semana: os botões existem, mas não fazem nada.
- Escolha do período nos relatórios.
- Segunda confirmação quando mais de 30% da turma ficaria inativa.

## O que mudou depois das imagens

- No painel, o cartão "Marcaram que não vão" sai, porque o botão "Não" deixou de existir.
- Na importação, entra a lista "Modelo da planilha" e a orientação de importar do último ano para o primeiro.
