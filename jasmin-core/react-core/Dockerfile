# =============================================================================
# Jasmin React frontend - multi-stage build
#   Stages:
#     deps    - npm ci against package*.json only (cached layer)
#     dev     - vite dev server with HMR
#     builder - produces /app/dist
#     nginx   - production: serves /app/dist via nginx, keeping the hashed
#               assets of the last releases on a volume
# =============================================================================

# The node stages name their base image literally, not through an ARG:
# Dependabot skips a FROM whose image comes from a build argument.

# -----------------------------------------------------------------------------
# deps - cached node_modules layer
# -----------------------------------------------------------------------------
FROM node:24-alpine AS deps

WORKDIR /app
RUN apk add --no-cache python3 make g++ libc6-compat

COPY package.json package-lock.json* .npmrc ./
# npm skips an optional package it can't download without failing, and the
# platform's rolldown binding is one: loading it here fails the layer, which
# would otherwise be cached without it and break every later build.
RUN npm ci && node -e "import('rolldown')"


# -----------------------------------------------------------------------------
# dev - vite dev server (source bind-mounted at runtime by compose)
# -----------------------------------------------------------------------------
FROM node:24-alpine AS dev

WORKDIR /app
ENV NODE_ENV=development \
    CHOKIDAR_USEPOLLING=true

COPY --from=deps /app/node_modules ./node_modules
COPY . .

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173"]


# -----------------------------------------------------------------------------
# builder - produces /app/dist for production
# -----------------------------------------------------------------------------
FROM node:24-alpine AS builder

WORKDIR /app
ENV NODE_ENV=production

COPY --from=deps /app/node_modules ./node_modules
COPY . .

# Empty baseURL: orval-generated paths already start with /api/, so a "/api"
# default would double-prefix to /api/api/... and 404 everything behind the
# gateway. compose passes VITE_API_URL="" explicitly; keep the image default
# aligned for direct ``docker build`` too.
ARG VITE_API_URL=
ARG VITE_APP_NAME="Jasmin Platform"
# Sentry DSN gets baked into the bundle at build time (Vite resolves
# ``import.meta.env.VITE_*`` statically). Empty value -> SDK no-op.
ARG VITE_SENTRY_DSN=""
# Super-admin/platform subdomain — baked into the bundle (superAdminHost.ts).
# Must be a build ARG or it silently defaults to "marillen" in every build.
ARG VITE_SUPER_ADMIN_SUBDOMAIN=marillen
# Id of this build (deploy.sh passes the git sha). Baked into the bundle and
# written to /build.json, so a running app notices a newer deploy and offers a
# reload. Empty -> no check.
ARG VITE_BUILD_ID=""
ENV VITE_API_URL=${VITE_API_URL} \
    VITE_APP_NAME=${VITE_APP_NAME} \
    VITE_SENTRY_DSN=${VITE_SENTRY_DSN} \
    VITE_SUPER_ADMIN_SUBDOMAIN=${VITE_SUPER_ADMIN_SUBDOMAIN} \
    VITE_BUILD_ID=${VITE_BUILD_ID}

RUN npm run build


# -----------------------------------------------------------------------------
# nginx - production runtime
# -----------------------------------------------------------------------------
FROM nginx:1.31-alpine AS nginx

# The security fixes Alpine has shipped since the base image was published.
# deploy.sh passes the day, which is part of this step's cache key: the first
# build of a day installs them again instead of reusing an older layer. Then our
# SPA-friendly config in place of the default site.
ARG SYSTEM_PACKAGES_DATE=""
RUN apk upgrade --no-cache \
    && rm /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Built SPA. The entry files (index.html, build.json, the icons) are served
# from the image; the hashed assets go onto the volume that keeps the last
# releases' too, which keep-release-assets.sh fills before nginx starts.
COPY --from=builder /app/dist /opt/jasmin/dist
RUN cp -R /opt/jasmin/dist/. /usr/share/nginx/html/ \
    && rm -rf /usr/share/nginx/html/assets
COPY --chmod=755 docker/keep-release-assets.sh /docker-entrypoint.d/40-keep-release-assets.sh

EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1

CMD ["nginx", "-g", "daemon off;"]
