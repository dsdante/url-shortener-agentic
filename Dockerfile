# Production image for the URL shortener backend (Gunicorn + Flask).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Never write .pyc files at runtime (the root filesystem is read-only) and
# flush log output immediately.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv/shortener

# Install the pinned runtime dependencies first so this layer is cached.
COPY requirements.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt

# Application code only; .dockerignore excludes everything else.
COPY shortener/ shortener/

# Run as an unprivileged user. /data is the persistent SQLite volume mount
# point and must be owned by this user so a fresh volume bootstraps; the
# secret mount point is created for the same reason.
RUN useradd --system --shell /usr/sbin/nologin shortener \
    && mkdir -p /data /run/secrets \
    && chown shortener:shortener /data /run/secrets

USER shortener

EXPOSE 8000

# Gunicorn serves shortener.wsgi:app with finite timeouts; logs go to
# stdout/stderr so the container runtime captures them.
CMD ["gunicorn", \
     "--bind=0.0.0.0:8000", \
     "--preload", \
     "--no-control-socket", \
     "--workers=2", \
     "--threads=4", \
     "--timeout=30", \
     "--graceful-timeout=15", \
     "--keep-alive=5", \
     "--error-logfile=-", \
     "shortener.wsgi:app"]
