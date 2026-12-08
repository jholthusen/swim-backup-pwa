FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl sqlite3 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY samples ./samples

# Bundle HTMX + Alpine.js locally so the container works offline too
RUN chmod +x scripts/download-vendor.sh && scripts/download-vendor.sh app/static/vendor || true

RUN mkdir -p /data
ENV SWIM_DB_PATH=/data/swim_backup.db
ENV SWIM_DEFAULT_LANES=8

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*"]
