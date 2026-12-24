# 008: entrar, sair e menu

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** 007
- **Pode ser paralelo com:** 012

## Objetivo

A pessoa entra no sistema, troca a senha provisória e vê só o menu do seu perfil, com o visual de `docs/administrativo/`.

## Contrato

- `GET/POST /entrar/`, `POST /sair/`, `GET/POST /senha/` (trocar a própria senha) e `GET /` (painel).
- Erro ao entrar: "Usuário ou senha incorretos.", igual para usuário inexistente, inativo ou senha errada.
- Depois de entrar, vai para o `next`, se for do próprio site, ou para `/`.
- Formulário de entrar: campos `usuario` e `senha`; `next` vem como campo ou como parâmetro do endereço. Quem já entrou e abre `/entrar/` vai para `/`. Depois de sair, vai para `/entrar/`.
- Formulário de trocar a senha: campos `senha_atual`, `senha_nova` e `senha_nova2`. Valem os validadores de senha do Django. Depois de trocar, vai para `/`.
- Com `deve_trocar_senha`, qualquer página leva a `/senha/`, menos `/sair/` e `/saude/`. Ao trocar, a marca some e a sessão continua. A senha nova não pode ser igual à provisória.
- `/` exige login. Na fase 1 mostra só o nome, o perfil e os atalhos permitidos. Os números entram na fase 4.
- Menu: cada item aparece só para quem pode abrir e só quando a tela existe. Neste spec, só "Painel".
- O menu fica num `<nav aria-label="Menu">`. `contas.menu.MENU` é a lista completa, e cada item tem `nome`, `url` e `perfis`: uma tupla de perfis (basta ter um), vazia para só o superusuário, ou `None` para qualquer pessoa logada. `contas.menu.itens_do_menu(usuario)` devolve a lista dos itens que a pessoa pode abrir, com `nome` e `url`.
- Bootstrap 5 e Open Sans servidos localmente, em `servidor/static/`, com a licença junto. Verde `#186B2E` e vermelho `#B3161B`.
- Página de 403 e de 404 em português.

## Critérios de aceite

- **CA-01:** Dado usuário e senha certos, quando entro, então vou para `/`; com `next` interno, para ele; com `next` de outro site, para `/`.
- **CA-02:** Dado usuário inexistente, inativo ou senha errada, quando tento entrar, então vejo a mesma mensagem e continuo de fora.
- **CA-03:** Dado um usuário com senha provisória, quando abro qualquer página, então vou para `/senha/`; depois de trocar, navego normalmente.
- **CA-04:** Dado um usuário com senha provisória, quando repito a mesma senha, então é recusada.
- **CA-05:** Dado `GET /sair/`, então não saio (405); com `POST`, saio.
- **CA-06:** Dado cada perfil, então o menu mostra só os itens permitidos.
- **CA-07:** Dado um anônimo, quando abro `/`, então vou para `/entrar/`.
- **CA-08:** (conferido à mão) As telas batem com as imagens, sem carregar nada de fora, e o Caddy serve os estáticos no Compose.

## Arquivos

- Criar: `servidor/contas/views.py`, `servidor/contas/urls.py`, `servidor/contas/forms.py`, `servidor/contas/middleware.py`, `servidor/contas/menu.py`, `servidor/templates/`, `servidor/static/`, testes
- Alterar: `servidor/config/settings.py`, `servidor/config/urls.py`

## Fora deste spec

- Recuperar senha por e-mail. Limite de tentativas (antes da fase 5).

## Dúvidas

Nenhuma.
