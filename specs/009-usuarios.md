# 009: cadastro de usuários

- **Fase:** 1
- **Situação:** Aprovado
- **Depende de:** 008
- **Pode ser paralelo com:** 012

## Objetivo

O superusuário cadastra as outras pessoas, escolhe os perfis e redefine senhas.

## Contrato

- `/usuarios/` (lista), `/usuarios/novo/`, `/usuarios/<id>/` (editar) e `POST /usuarios/<id>/senha/`. Só o superusuário.
- `contas.services`: `criar_usuario(nome, login, perfis, superusuario=False)` e `redefinir_senha(usuario)` devolvem a senha provisória; `alterar_usuario(usuario, nome, perfis, superusuario, ativo)`. Erro de regra: `contas.excecoes.RegraDeUsuario`, com mensagem para a tela.
- A senha provisória é gerada pelo sistema, com pelo menos 10 caracteres, e aparece uma vez só, na resposta. Não vai para log nem para a sessão.
- Pode ter os dois perfis. Precisa de ao menos um, a não ser que seja superusuário.
- Usuário não é apagado: fica inativo. Quem fica inativo perde o acesso na hora.
- Sempre sobra ao menos um superusuário ativo, e ninguém inativa nem rebaixa a si mesmo.
- O login não diferencia maiúsculas para efeito de repetição e não muda depois de criado.

## Critérios de aceite

- **CA-01:** Dado um superusuário, quando crio alguém com os dois perfis, então a pessoa entra com a senha provisória, é levada a trocá-la e tem os dois perfis.
- **CA-02:** Dado um login existente, mudando só maiúsculas, então a criação é recusada.
- **CA-03:** Dado nenhum perfil e não superusuário, então é recusado.
- **CA-04:** Dado o último superusuário ativo, ou eu mesmo, quando tento inativar ou rebaixar, então é recusado.
- **CA-05:** Dado alguém com sessão aberta, quando é inativado, então a próxima página o manda para `/entrar/`.
- **CA-06:** Dada uma senha redefinida, então a antiga deixa de valer e a troca é exigida.
- **CA-07:** Dados os perfis Cardápio e Alunos, quando abrem qualquer rota de `/usuarios/`, então recebem 403, inclusive por `POST`.

## Arquivos

- Criar: `servidor/contas/services.py`, `servidor/contas/excecoes.py`, templates, testes
- Alterar: `servidor/contas/views.py`, `servidor/contas/urls.py`, `servidor/contas/forms.py`, menu em `servidor/templates/`

## Fora deste spec

- Cadastro de terminais (fase 3).

## Dúvidas

Nenhuma.
