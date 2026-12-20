# Tabby in one image with two runtime modes (P4, P5), chosen by TABBY_MODE:
#
#   docker build -t tabby .
#
#   # showcase: the public crash-safety demo (seeded data, resets every night)
#   docker run --rm -e TABBY_MODE=showcase -p 8000:8000 tabby
#
#   # product (the default): real Firebase accounts, your data on a volume
#   docker run -v tabby-data:/app/data -p 8000:8000 \
#     -e FIREBASE_PROJECT_ID=... -e FIREBASE_API_KEY=... -e FIREBASE_AUTH_DOMAIN=... tabby
#
# serve.py reads TABBY_MODE. Showcase runs live_demo.py (`app.py --public-demo
# --reset`: demo banner, no receipt scanning, waitress, data wiped nightly).
# Product runs `app.py --product` (accounts required, no demo features, data
# kept, a cold backup every night, unfinished settle-ups finished at start).
# The app listens on $PORT (default 8000); the mock service stays on 127.0.0.1
# inside the container. No secrets are baked in: product's Firebase settings
# come from the environment at run time. Receipt scanning is off in both modes.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

# Runtime dependencies only (pinned); no pytest, no Node. firebase-admin is
# for product mode's sign-in; one image serves both modes, so it is in here.
COPY requirements.txt requirements-accounts.txt ./
RUN pip install -r requirements.txt -r requirements-accounts.txt

# The code, the hand-checked fixtures the app reads (samples, Roommates
# history) and the committed frontend/dist; .dockerignore keeps the rest out.
COPY . .

# A non-root user. The code stays owned by root (read-only to the app); only
# data/ is writable: showcase wipes it at every start and every night; product
# keeps it (mount a volume there). A named volume copies this ownership.
RUN useradd --create-home --uid 10001 tabby \
    && mkdir -p /app/data \
    && chown tabby:tabby /app/data
USER tabby

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "serve.py", "--check"]
CMD ["python", "serve.py"]
