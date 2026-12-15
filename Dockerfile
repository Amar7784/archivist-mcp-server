FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    ARCHIVIST_STATE_DIR=/data/state PORT=8000
WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY archivist ./archivist
COPY data/kb ./data/kb

RUN useradd --create-home appuser && mkdir -p /data/state && chown -R appuser /app /data
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://localhost:{os.environ.get(\"PORT\", 8000)}/health')"
# Streamable HTTP on /mcp. ARCHIVIST_HTTP_TOKEN is required: the server refuses to start here without a
# random token of 32+ characters. Generate one: python -c "import secrets; print(secrets.token_urlsafe(32))"
# For stdio instead: docker run -i --rm <image> python -m archivist
CMD ["sh", "-c", "python -m archivist --transport http --host 0.0.0.0 --port ${PORT}"]
