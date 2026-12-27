# Estado do projeto

Leia este arquivo ao começar uma sessão. Atualize-o ao encerrar, como em `specs/LEIA-ME.md`.

**Atualizado em:** 25/12/2026, no fechamento da fase 3.

## Onde estamos

- Fases 1, 2 e 3 estão no `development`. Nada foi para o `main`: isso é só do responsável.
- Specs 001 a 031 prontos. O 032 (teste no Render) está em rascunho e espera o ok do responsável.
- Suítes: 2.417 testes no servidor, 1.171 no terminal e 5 cenários de ponta a ponta. Todos passam.
- Nada foi testado ainda no TV Box, na VPS nem no Render.

## Decisões desta fase

- Data errada no terminal: os registros são corrigidos no administrativo.
- Terminal parado por mais de 120 dias: aceita com aviso.
- Processo dos agentes: ver `specs/LEIA-ME.md`. O codificador usa Sonnet em teste por 3 specs, e nenhum passou por ele ainda.

## À espera do responsável

1. Ok do spec 032, para pôr as duas aplicações no Render com dados fictícios.
2. Limite conhecido do relógio (spec 026): aceitar ou corrigir. Um segundo toque do mesmo aluno pode se perder se o relógio voltar entre os dois, com menos de cerca de 1 minuto entre eles e um envio no meio.
3. Chip, memória e Armbian dos dois TV Box.
4. Porta UDP 123 liberada na rede do campus.
5. Repositório privado e `main` protegido, antes de qualquer dado real.
6. Matrícula com barra, hífen ou letras: existe?

As questões abertas e as pendências técnicas estão no fim do `INTENT.md`.

## Pendências técnicas novas

- Rodar o roteiro de ponta a ponta numa máquina que construa a imagem do servidor. No ambiente dos agentes, o certificado do proxy impede o `pip install`, e foi usada uma imagem base alternativa.
- Banco fictício do terminal gerado antes do spec 027 pode mostrar foto quebrada. Apague e gere de novo.

## Para comparar o custo

Médias por agente, em preço de API. A fase 3 fechou com só 4 revisões nas regras novas, então é um começo, não uma prova.

| Agente | Antes das regras novas | Depois |
|---|---|---|
| Testador | US$ 1,96 | medir |
| Codificador | US$ 1,12 | medir |
| Revisor | US$ 1,13 | US$ 0,72 |
