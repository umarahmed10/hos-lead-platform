# HOS Lead Platform v2 — container image
# Runs on any container host that supports long-running processes and a
# persistent volume: Render, Railway, Fly.io, or your own VPS.
#
# IMPORTANT: run with a SINGLE worker. The scraping pipeline is an in-process
# singleton with a background thread and on-disk state; multiple workers would
# each hold separate, conflicting state.

FROM python:3.12-slim

# curl_cffi ships its own bundled libcurl-impersonate, but we still want
# CA certificates for outbound TLS (BBB + Google Places).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# State lives on a mounted volume in production (set DATA_DIR=/data and
# attach a disk at /data on your host).
ENV DATA_DIR=/data
RUN mkdir -p /data

# Hosts inject $PORT; default to 5050 for local `docker run`.
ENV PORT=5050
EXPOSE 5050

# One worker (singleton pipeline), several threads for concurrent status polls.
# --timeout 120 so the worker isn't killed during heavier requests.
CMD gunicorn --workers 1 --threads 8 --timeout 120 --bind 0.0.0.0:${PORT} app:app
