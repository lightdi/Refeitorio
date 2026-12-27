# Estado do projeto

Leia este arquivo ao começar uma sessão. Atualize-o ao encerrar, como em `specs/LEIA-ME.md`.

**Atualizado em:** 27/12/2026, com o responsável testando no Render e no TV Box.

## Onde estamos

- Fases 1, 2 e 3 estão no `development` e no `main`, junto por ordem do responsável.
- Specs 001 a 034 prontos. O 033 e o 034, pedidos no teste, puseram na tela do aluno o relógio e a última atualização, em vermelho quando a tentativa falha.
- O ambiente do Render foi criado, com cardápios fictícios. Falta o responsável confirmar o CA-06 do 032.
- O TV Box usa o `main`. O roteiro de instalação e de quiosque ainda não está no repositório: fica para a fase 5.
- Suítes: 2.417 testes no servidor, 1.189 no terminal e 26 em `testes-integrados/` (5 de ponta a ponta e 21 do Render). Todos passam.
- Os agentes não têm acesso ao TV Box, à VPS nem ao Render: o que roda lá só vale depois de o responsável confirmar.

## Decisões desta fase

- Data errada no terminal: os registros são corrigidos no administrativo.
- Terminal parado por mais de 120 dias: aceita com aviso.
- Processo dos agentes: ver `specs/LEIA-ME.md`. O codificador usa Sonnet em teste por 3 specs, e o 032 foi o primeiro: uma reprovação, corrigida numa rodada.
- Limite conhecido do relógio (spec 026): aceito e anotado no spec. Um segundo toque do mesmo aluno pode se perder se o relógio voltar entre os dois, com menos de cerca de 1 minuto entre eles e um envio no meio.

## À espera do responsável

1. Resultado do teste no Render e no TV Box: toque, tamanho da tela, memória com o navegador e leitura da letra pequena do cabeçalho.
2. Dizer se o `CLAUDE.md` deve citar `render/`.
3. O segundo TV Box é igual ao primeiro? O primeiro tem chip H313, 978 MB de memória, Armbian trixie e Python 3.13.
4. Porta UDP 123 liberada na rede do campus.
5. Repositório privado e `main` protegido, antes de qualquer dado real.
6. Matrícula com barra, hífen ou letras: existe?

As questões abertas e as pendências técnicas estão no fim do `INTENT.md`.

## Pendências técnicas novas

- **Antes de aluno real:** com o servidor no ar, a sincronização ainda grava num banco do terminal que se corrompeu em parte (`aluno`, `cardapio` ou `recusa`). Precisa de spec próprio.
- Se a rotina de sincronização parar, ou o banco se corromper, a tela pode continuar mostrando a última tentativa como certa. Ficou proposto ao responsável o vermelho também depois de 15 minutos sem atualizar.
- Todo envio ao `development` pode reimplantar o ambiente do Render e apagar o banco e as fotos do terminal de teste.
- O `render.yaml` não foi comparado com a referência do Render, que está bloqueada na rede dos agentes.
- Rodar o roteiro de ponta a ponta numa máquina que construa a imagem do servidor. No ambiente dos agentes, o certificado do proxy impede o `pip install`, e foi usada uma imagem base alternativa.
- Banco fictício do terminal gerado antes do spec 027 pode mostrar foto quebrada. Apague e gere de novo.

## Para comparar o custo

Médias por agente, em preço de API. Entre parênteses, quantas execuções. São poucas, e algumas foram correções curtas: é um começo, não uma prova.

| Agente | Antes das regras novas | Depois |
|---|---|---|
| Testador | US$ 1,96 | US$ 0,82 (3) |
| Codificador | US$ 1,12 | US$ 0,25 (2, em Sonnet) |
| Revisor | US$ 1,13 | US$ 0,64 (6) |
