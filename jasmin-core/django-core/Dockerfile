# =============================================================================
# Jasmin Django backend - multi-stage build
#   Stages:
#     base    - common system layer (used by builder, dev, runtime)
#     builder - installs poetry deps into /app/.venv
#     dev     - includes dev dependencies, source mounted at runtime via compose
#     runtime - lean production image, runs gunicorn via entrypoint
# =============================================================================

# -----------------------------------------------------------------------------
# base — named literally, not through an ARG: Dependabot skips a FROM whose
# image comes from a build argument.
# -----------------------------------------------------------------------------
FROM python:3.14-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.settings

# Runtime libs needed in every stage (libpq for psycopg, postgresql-client for
# pg_isready / psql in the entrypoint, gettext for compilemessages, fonts for
# WeasyPrint PDF generation, ghostscript for factur-x PDF/A-3 normalisation of
# uploaded e-invoices — see apps/commissioning/services/facturx_pdfa3.py).
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
        postgresql-client \
        gettext \
        libpango-1.0-0 \
        libpangoft2-1.0-0 \
        libharfbuzz0b \
        libcairo2 \
        libgdk-pixbuf-2.0-0 \
        libffi8 \
        shared-mime-info \
        fonts-dejavu-core \
        ghostscript \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app


# -----------------------------------------------------------------------------
# builder - installs python dependencies into /app/.venv
# -----------------------------------------------------------------------------
FROM base AS builder

ENV POETRY_VERSION=2.4.1 \
    POETRY_HOME=/opt/poetry \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_VIRTUALENVS_CREATE=true \
    POETRY_CACHE_DIR=/tmp/poetry_cache

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Poetry from PyPI at the pinned version, into a venv of its own; the
# installer script would be piped into python3 unverified. Only the poetry
# command goes into $POETRY_HOME/bin, which is on PATH: the venv's own python
# there would shadow the app's.
# Its dependencies aren't pinned: three days let a hijacked release be withdrawn.
RUN python3 -m venv "$POETRY_HOME/venv" \
    && "$POETRY_HOME/venv/bin/pip" install --no-cache-dir --uploaded-prior-to=P3D "poetry==${POETRY_VERSION}" \
    && mkdir -p "$POETRY_HOME/bin" \
    && ln -s "$POETRY_HOME/venv/bin/poetry" "$POETRY_HOME/bin/poetry"
ENV PATH="${POETRY_HOME}/bin:${PATH}"

COPY pyproject.toml poetry.lock ./

# Install ALL deps here; runtime stage will not bring in the dev group anyway
# because we only copy /app/.venv after a re-install without dev for runtime.
ARG INSTALL_DEV=false
RUN if [ "$INSTALL_DEV" = "true" ] ; then \
        poetry install --no-root --no-interaction --no-ansi ; \
    else \
        poetry install --no-root --without dev --with production --no-interaction --no-ansi ; \
    fi \
    && rm -rf "$POETRY_CACHE_DIR"


# -----------------------------------------------------------------------------
# dev - source code is bind-mounted by docker-compose.dev.yml
# -----------------------------------------------------------------------------
FROM base AS dev

# Re-run the builder stage with dev deps. We just copy a venv built with
# INSTALL_DEV=true. To keep this Dockerfile self-contained we install poetry
# here too and re-resolve.
ENV POETRY_VERSION=2.4.1 \
    POETRY_HOME=/opt/poetry \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true

# Only packages at least three days old, as in the builder stage.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv "$POETRY_HOME/venv" \
    && "$POETRY_HOME/venv/bin/pip" install --no-cache-dir --uploaded-prior-to=P3D "poetry==${POETRY_VERSION}" \
    && mkdir -p "$POETRY_HOME/bin" \
    && ln -s "$POETRY_HOME/venv/bin/poetry" "$POETRY_HOME/bin/poetry"
ENV PATH="${POETRY_HOME}/bin:/app/.venv/bin:${PATH}"

COPY pyproject.toml poetry.lock ./
RUN poetry install --no-root --no-interaction --no-ansi

# Source code will be bind-mounted; copy it anyway so the image is usable
# standalone (e.g. for one-off `docker run` commands).
COPY . .
RUN chmod +x /app/docker_entrypoint.sh \
    && mkdir -p /app/staticfiles /app/media /app/logs

EXPOSE 8000
ENTRYPOINT ["/app/docker_entrypoint.sh"]
CMD ["runserver"]


# -----------------------------------------------------------------------------
# runtime - production image
# -----------------------------------------------------------------------------
FROM base AS runtime

# The non-root user.
RUN groupadd --system django && useradd --system --gid django --home /app django

# Bring in the venv from the builder stage (without dev deps).
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:${PATH}"

# The security fixes the distribution has shipped since the base image was
# published. deploy.sh passes the day, which is part of this step's cache key:
# the first build of a day installs them again instead of reusing an older
# layer. Below the venv, which every release kept would otherwise store anew.
ARG SYSTEM_PACKAGES_DATE=""
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# The source stays root's, so code running as django can't rewrite the app it
# runs; django owns only what the app writes: static files, media and logs.
COPY . .
RUN chmod +x /app/docker_entrypoint.sh \
    && mkdir -p /app/staticfiles /app/media /app/logs \
    && chown -R django:django /app/staticfiles /app/media /app/logs

# django's home, /app, is root's too: per-user caches (fontconfig's, which
# WeasyPrint fills) go to /tmp instead.
ENV XDG_CACHE_HOME=/tmp/.cache

# Without its C implementation psycopg would fall back to a slow pure-Python
# one without a word; this makes the start fail instead.
ENV PSYCOPG_IMPL=c

USER django

EXPOSE 8000

# Python, as the image carries no curl; compose's healthcheck says the same.
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/', timeout=5)"]

# The release deploy.sh builds (<UTC time>-<git hash>), which every error report
# carries. Baked into the image, so the image a rollback switches back to
# reports its own release. Empty outside a deploy. Last, as it changes with
# every build.
ARG JASMIN_RELEASE=""
ENV JASMIN_RELEASE=${JASMIN_RELEASE}

ENTRYPOINT ["/app/docker_entrypoint.sh"]
CMD ["gunicorn"]
