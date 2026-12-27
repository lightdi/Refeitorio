# Só para o ambiente de teste do Render (spec 032). O contexto é a raiz do repositório.
FROM caddy:2 AS caddy
# A cópia perde a permissão especial do arquivo, que o contêiner sem root não precisa
# e que pode impedir o programa de abrir.
RUN cp /usr/bin/caddy /caddy

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PASTA_FOTOS=/app/fotos

COPY --from=caddy /caddy /usr/local/bin/caddy

WORKDIR /app

COPY servidor/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home --uid 1000 refeitorio \
    && install -d -o refeitorio -g refeitorio fotos

COPY servidor/ .
RUN CHAVE_SECRETA=so-para-montar-a-imagem python manage.py collectstatic --noinput

COPY render/comum.sh render/servidor/entrada.sh render/servidor/superusuario.py render/servidor/cardapios.py render/servidor/Caddyfile /render/
COPY terminal/refeitorio_terminal/static/pratos /render/pratos

USER refeitorio
CMD ["bash", "/render/entrada.sh"]
