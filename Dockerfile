FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HISTORY_DIR=/app/historial \
    PORT=8080

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app

RUN useradd --create-home appuser \
    && mkdir -p /app/historial \
    && chown -R appuser:appuser /app/historial
USER appuser

EXPOSE 8080
# Cloud Run inyecta $PORT; --proxy-headers respeta X-Forwarded-* del balanceador de Google.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips "*"
