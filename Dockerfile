# Tabby's live demo (P4): the app and the mock payment service in one image.
#
#   docker build -t tabby-demo .
#   docker run --rm -p 8000:8000 tabby-demo      # then open http://localhost:8000
#
# live_demo.py runs `app.py --public-demo --reset` (a demo banner, no receipt
# scanning, waitress) and resets the data every night at RESET_HOUR_UTC. The
# app listens on $PORT (default 8000) on all addresses; the mock service stays
# on 127.0.0.1 inside the container and its inbox is served through the app at
# /inbox. No secrets: nothing here needs a key or a password.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

# Runtime dependencies only (requirements.txt, pinned); no pytest, no Node.
COPY requirements.txt .
RUN pip install -r requirements.txt

# The code, the hand-checked fixtures the app reads (samples, Roommates
# history) and the committed frontend/dist; .dockerignore keeps the rest out.
COPY . .

# A non-root user. The code stays owned by root (read-only to the app); only
# data/ is writable, and it is wiped at every start and every night anyway.
RUN useradd --create-home --uid 10001 tabby \
    && mkdir -p /app/data \
    && chown tabby:tabby /app/data
USER tabby

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "live_demo.py", "--check"]
CMD ["python", "live_demo.py"]
