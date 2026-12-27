# Só para o ambiente de teste do Render (spec 032). O contexto é a raiz do repositório.
# No TV Box, o terminal não usa Docker.
FROM caddy:2 AS caddy
# A cópia perde a permissão especial do arquivo, que o contêiner sem root não precisa
# e que pode impedir o programa de abrir.
RUN cp /usr/bin/caddy /caddy

FROM python:3.12-slim

# O Render não tem relógio para ajustar: o comando não faz nada.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    TERMINAL_PORTA=8000 \
    TERMINAL_BANCO=/dados/terminal.sqlite3 \
    TERMINAL_FOTOS=/dados/fotos \
    TERMINAL_AJUSTAR_RELOGIO=/bin/true

COPY --from=caddy /caddy /usr/local/bin/caddy

WORKDIR /app

COPY terminal/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home --uid 1000 refeitorio \
    && install -d -o refeitorio -g refeitorio /dados

COPY terminal/refeitorio_terminal/ refeitorio_terminal/
COPY render/comum.sh render/terminal/entrada.sh render/terminal/Caddyfile /render/

USER refeitorio
CMD ["bash", "/render/entrada.sh"]
