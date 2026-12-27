# Tela do aluno: visual aprovado

- `1-lista.png` a `5-registrado.png`: imagens da tela.
- `prototipo-fonte.html`: fonte do protótipo, para consultar textos, medidas, cores e a lógica da barra de rolagem. Não roda sozinho, porque usa marcações próprias da ferramenta de design (`x-dc`, `sc-for`, `sc-if`). Reescreva em HTML, CSS e JavaScript puros.
- `imagens/`: símbolo do IF e fotos dos pratos, recortados de um print. São provisórios e têm baixa resolução.

Os alunos e as matrículas são fictícios. O cardápio é o de 14 a 18/12/2026, usado como exemplo.

## Medidas

Desenhada para 1366 × 768. Precisa se ajustar a outras resoluções de monitor sem cortar nada.

| Elemento | Valor |
|---|---|
| Verde principal | `#186B2E` |
| Vermelho: confirmação de "Desfazer" e aviso de que não atualizou | `#B3161B` |
| Fundo | `#F3F6F4` |
| Linha de quem já registrou | `#E4EAE6`, texto `#55605A` |
| Fundo do cardápio | `#FFF9E6` |
| Altura da linha do aluno | 80 px, com 10 px entre linhas |
| Botão "Almoçar" | 116 × 60 px |
| Barra de rolagem | 52 px de largura, botões de 72 px de altura |
| Passo de cada clique na rolagem | 5 alunos |
| Painel do cardápio | 360 px de largura |

A fonte é Open Sans. Sirva o arquivo localmente, porque o terminal funciona sem internet.

## O que o protótipo ainda não tem

- Fechar a confirmação sozinha depois de 10 segundos.
- Aviso de "Cardápio não cadastrado".
- A tela de conferir e ajustar a data ao ligar.
- Guardar o último curso e a última turma depois de reiniciar.

O aviso "Registrado" some sozinho depois de 1,6 segundo.

## O que mudou depois das imagens

As imagens e o protótipo ainda mostram a versão antiga. Vale o que está aqui:

- O botão "Não" saiu. Fica só "Almoçar".
- "Trocar" virou "Desfazer", com a confirmação "Desfazer o registro de hoje?".
- A matrícula aparece só com os 4 últimos dígitos.
- No cabeçalho, embaixo da data, em letra pequena e numa linha só: a hora do terminal contando e quando os dados chegaram do servidor pela última vez, como `14:32:07 · Atualizado em 27/12 às 14:30`. Sem nenhuma sincronização: `14:32:07 · Ainda não atualizado`. Se a última tentativa de falar com o servidor falhou, o texto vira `Não atualizou. Última: 27/12 às 14:30` (ou só `Não atualizou`, se nunca atualizou), em letra branca sobre fundo vermelho; o relógio e o " · " ficam como estão.
