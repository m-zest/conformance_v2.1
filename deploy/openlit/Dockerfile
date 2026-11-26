# Conformance build of OpenLIT.
#
# The OpenLIT 2.2.0 web interface with the Conformance logo, colours, fonts and navigation, and
# without external links (founder card, documentation, GitHub). The OTLP receiver, the realtime
# engine, the database migrations and the entrypoint come unchanged from the official image.
#
# The changes are in conformance.patch (source changes) and brand/ (fonts and icon), so they can
# be reviewed, and re-applied to a newer OpenLIT release. OpenLIT is Apache 2.0 software by the
# OpenLIT authors: https://github.com/openlit/openlit
#
# Built by docker compose. On its own:
#   docker build -t conformance-openlit:2.2.0 deploy/openlit
#
# Needs network access to github.com, ghcr.io and npm during the build, and about 4 GB of memory.

ARG OPENLIT_VERSION=2.2.0
ARG OPENLIT_BASE=ghcr.io/openlit/openlit:${OPENLIT_VERSION}

FROM node:20-bookworm AS ui
ARG OPENLIT_VERSION
WORKDIR /openlit
RUN git clone --depth 1 --branch "openlit-${OPENLIT_VERSION}" https://github.com/openlit/openlit.git .
COPY conformance.patch /tmp/conformance.patch
RUN git apply --whitespace=nowarn /tmp/conformance.patch
WORKDIR /openlit/src/client
COPY brand/fonts/ public/fonts/
COPY brand/icon.svg src/app/icon.svg
RUN rm -f src/app/favicon.ico
ENV PRISMA_CLI_BINARY_TARGETS=debian-openssl-3.0.x,linux-arm64-openssl-3.0.x \
    NEXT_TELEMETRY_DISABLED=1 \
    NODE_OPTIONS=--max-old-space-size=4096
RUN npm install --no-audit --no-fund && npx prisma generate && npm run build

FROM ${OPENLIT_BASE}
ARG OPENLIT_VERSION
WORKDIR /app/client
# Replace the stock web interface with the Conformance build. Everything else stays as shipped.
RUN rm -rf .next public
COPY --from=ui /openlit/src/client/.next/standalone ./
COPY --from=ui /openlit/src/client/public ./public
COPY --from=ui /openlit/src/client/.next/static ./.next/static
LABEL org.opencontainers.image.title="Conformance Observability" \
      org.opencontainers.image.description="OpenLIT ${OPENLIT_VERSION} with the Conformance theme and navigation" \
      org.opencontainers.image.licenses="Apache-2.0"
