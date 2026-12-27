# 032: ambiente de teste no Render

- **Fase:** 3
- **Situação:** Pronto
- **Depende de:** todos da fase, menos o 031
- **Pode ser paralelo com:** 031

## Objetivo

O responsável testa o servidor e a tela do aluno pelo navegador, sem instalar nada. É temporário e só tem dados fictícios.

## Contrato

- Tudo fica em `render/`, mais o `render.yaml` na raiz. Nada disso vai para o TV Box nem para a VPS, e o código das duas aplicações não muda.
- O `render.yaml` descreve um PostgreSQL 17 e dois serviços web com Docker, no plano gratuito, a partir do `development`. Nenhum segredo no arquivo: a chave do Django é gerada pelo Render, e as senhas são digitadas por quem cria o ambiente.
- **Servidor:** o Caddy atende a porta que o Render define, entrega os estáticos e repassa ao Gunicorn, que só escuta por dentro. Ao subir: migrações, dados fictícios, cardápios fictícios do almoço (esta semana e a próxima, só nos dias vazios) e o superusuário, cada um só se faltar.
- **Terminal:** o Caddy pede usuário e senha antes de qualquer página, menos `/saude/`. O Flask continua só em `127.0.0.1`. No mesmo contêiner roda a rotina de sincronização, e o ajuste do relógio é um comando que não faz nada.
- **Sem as senhas, o contêiner não sobe.** O terminal nunca fica aberto por engano.
- O terminal é cadastrado como no uso real: o responsável gera o token na tela "Terminais" e o cola no Render. Sem token, a tela mostra "Aguardando os dados do servidor".
- `render/LEIA-ME.md` ensina, em passos curtos, a criar, testar e apagar o ambiente, e diz o que some quando o serviço dorme.

**Nomes fixos:**

| Item | Servidor | Terminal |
|---|---|---|
| Imagem, com a raiz do repositório como contexto | `render/servidor/Dockerfile` | `render/terminal/Dockerfile` |
| Preenchidas por quem cria | `ADMIN_USUARIO`, `ADMIN_SENHA` | `ACESSO_USUARIO`, `ACESSO_SENHA`, `TERMINAL_SERVIDOR_URL`, `TERMINAL_TOKEN` |
| Obrigatórias para subir | `ADMIN_USUARIO`, `ADMIN_SENHA`, `CHAVE_SECRETA`, `BANCO_SENHA` | `ACESSO_USUARIO`, `ACESSO_SENHA` |
| Definidas pelo Render | `PORT`, `RENDER_EXTERNAL_HOSTNAME`, `BANCO_*`, `CHAVE_SECRETA` | `PORT` |

- O HTTPS termina no Render, e o Caddy recebe HTTP. Ele informa `https` ao Django, senão os formulários são recusados. O endereço permitido vem de `RENDER_EXTERNAL_HOSTNAME`.
- `DEPURAR=1` vale só para o comando dos dados fictícios, nunca para o Gunicorn.
- Se um dos processos do contêiner morrer, o contêiner para com erro, e o Render o sobe de novo.
- Os contêineres rodam sem root, e a senha de acesso fica no Caddy só embaralhada.

## Critérios de aceite

- **CA-01:** Dadas as duas imagens no Docker local, quando sobem com as variáveis do Render, então `/saude/` responde nas duas, e as telas abrem com estilo e imagens.
- **CA-02:** Dado o terminal sem usuário e senha, ou com senha errada, então 401 em todo endereço, menos `/saude/`.
- **CA-03:** Dada uma senha ausente, então o contêiner não sobe e diz qual variável falta.
- **CA-04:** Dado o token colado no terminal, então os alunos aparecem, e um almoço registrado chega ao servidor.
- **CA-05:** Dado o contêiner recriado, então o servidor não repete dados nem troca a senha do superusuário.
- **CA-06:** (conferido pelo responsável) O ambiente sobe na conta dele no Render.

## Arquivos

- Criar: `render.yaml`, `render/`, `testes-integrados/test_render.py`
- Alterar: `.gitignore`, se preciso, e `CLAUDE.md` só com o ok do responsável

## Fora deste spec

- Dados reais, domínio próprio e plano pago.
- Provar que nada se perde: no plano gratuito, os arquivos somem quando o serviço dorme. Isso é do 031 e da fase 5.

## Dúvidas

Nenhuma.
