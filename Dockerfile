# Image unique de l'application : l'API, l'interface, l'ERP simulé et le générateur de données NovaTel
# utilisent la même image avec des commandes différentes (voir docker-compose.yml).
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app

RUN pip install --no-cache-dir "uv>=0.9,<1"
WORKDIR /app

# Dépendances d'abord : cette couche n'est reconstruite que si pyproject.toml ou uv.lock changent.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

COPY . .

# Utilisateur non privilégié ; /data reçoit les données générées (volume partagé).
RUN useradd --create-home app && mkdir -p /data && chown -R app:app /data /app
USER app
EXPOSE 8000 8100 8501
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
