FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Os volumes dos estáticos e das fotos herdam o dono destas pastas; sem isso, seria o root.
RUN useradd --create-home --uid 1000 refeitorio \
    && install -d -o refeitorio -g refeitorio staticfiles fotos

COPY . .

USER refeitorio
EXPOSE 8000
ENTRYPOINT ["./entrada.sh"]
