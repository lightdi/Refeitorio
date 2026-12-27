# Ambiente de teste no Render

Serve para testar, pelo navegador, a área administrativa e a tela do aluno. É temporário.

**Use só dados fictícios. Nunca envie planilha real nem digite nome ou matrícula de aluno de verdade.**

## Criar

1. Entre em `https://dashboard.render.com` com a sua conta.
2. Clique em **New** e depois em **Blueprint**.
3. Conecte o GitHub e escolha o repositório do Refeitório, no branch `development`.
4. O Render pede alguns valores. Invente senhas novas e anote:
   - `ADMIN_USUARIO` e `ADMIN_SENHA`: entrada na área administrativa.
   - `ACESSO_USUARIO` e `ACESSO_SENHA`: protegem a tela do aluno. A senha pode ter até 72 caracteres, e cada letra com acento conta 2.
   - `TERMINAL_SERVIDOR_URL` e `TERMINAL_TOKEN`: deixe em branco por enquanto.
5. Confirme e espere os dois serviços ficarem **Live**. Leva alguns minutos.

## Ligar a tela do aluno ao servidor

1. Abra o serviço `refeitorio-teste-servidor` e copie o endereço que aparece no alto (começa com `https://`).
2. Abra o endereço e entre com `ADMIN_USUARIO` e `ADMIN_SENHA`.
3. Vá em **Terminais**, clique em **Novo terminal**, dê um nome, escolha o refeitório e salve.
4. Na lista, clique em **Editar** no terminal criado, clique em **Gerar token** e copie o token. Trate como senha.
5. No Render, abra o serviço `refeitorio-teste-terminal` e vá em **Environment**.
6. Cole o endereço do servidor em `TERMINAL_SERVIDOR_URL` e o token em `TERMINAL_TOKEN`.
7. Salve, escolhendo a opção que implanta de novo, e espere ficar **Live**.
8. Abra o endereço do serviço do terminal e entre com `ACESSO_USUARIO` e `ACESSO_SENHA`.

Sem o token, a tela pede primeiro a data e a hora e depois mostra "Aguardando os dados do servidor".

## O que conferir

1. As telas abrem com cores, logotipo e imagens.
2. A tela do aluno pede usuário e senha.
3. Os cursos, turmas e alunos fictícios aparecem na tela do aluno.
4. Registre um almoço na tela do aluno e, depois de alguns instantes, abra **Terminais** na área administrativa: olhe **Última sincronização** e **Recusados**. Isso mostra que o terminal sincronizou, não o almoço: nenhuma tela mostra os almoços ainda.
5. O almoço do dia aparece na tela do aluno, com foto. O servidor cria cardápios fictícios para esta semana e a próxima, a cada vez que sobe, e só nos dias vazios.
6. Mude um cardápio na área administrativa e veja se a mudança chega à tela do aluno. Pode levar até 5 minutos.

## O que some

- O serviço grátis **dorme** depois de 15 minutos sem acesso. O primeiro acesso seguinte leva cerca de 1 minuto. Abra primeiro o servidor e depois o terminal.
- Enquanto o terminal dorme, ele não sincroniza.
- Ao dormir ou implantar de novo, o terminal **perde tudo o que guardava**, inclusive os almoços ainda não enviados. Ele baixa os alunos de novo. Sem o token, pede a data outra vez.
- No servidor, o que está no banco continua, mas as **fotos** que você enviar somem. As dos cardápios fictícios voltam sozinhas.
- O **banco grátis vence 30 dias** depois de criado. Há mais 14 dias antes de o Render apagá-lo.
- Os dois serviços dividem 750 horas grátis por mês, e a conta só pode ter um banco grátis.

## Trocar senhas

- `ACESSO_USUARIO` e `ACESSO_SENHA`: mude no Render e implante de novo.
- Senha da área administrativa: troque dentro do próprio sistema. Mudar `ADMIN_SENHA` no Render **não** troca a senha de quem já existe.

## Apagar tudo

1. No Render, abra cada um dos dois serviços, vá em **Settings** e clique em **Delete Web Service**.
2. Abra o banco `refeitorio-teste-banco` e apague-o do mesmo jeito (**Delete Database**).
3. Em **Blueprints**, apague o blueprint, para o Render não recriar nada.
