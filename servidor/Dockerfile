FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# O volume dos estáticos herda o dono desta pasta; sem isso, seria do root.
RUN useradd --create-home --uid 1000 refeitorio \
    && install -d -o refeitorio -g refeitorio staticfiles

COPY . .

USER refeitorio
EXPOSE 8000
ENTRYPOINT ["./entrada.sh"]
