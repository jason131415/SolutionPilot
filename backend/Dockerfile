FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# DOCX architecture diagrams require an actual Chinese font on Linux.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app
COPY tests/fixtures ./tests/fixtures
# Sprint 46: entrypoint resolves nginx's container IP at start so uvicorn
# trusts X-Forwarded-For only from the reverse proxy (see docker-entrypoint.sh).
COPY docker-entrypoint.sh .
RUN sed -i 's/\r$//' docker-entrypoint.sh && chmod +x docker-entrypoint.sh

EXPOSE 8000

# Apply migrations, then serve the API behind the nginx proxy (trusting its
# X-Forwarded-For for per-client rate limiting).
CMD ["sh", "/app/docker-entrypoint.sh"]
