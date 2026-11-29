# Conformance test sandbox: runs generated code against tests. Used by docker-compose.routing.yml.
# The container runs with no network, a read-only root file system, no capabilities and a
# non-root user; see sandbox_server/runner.py for the limits applied to every run.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv
COPY sandbox/requirements.txt sandbox/requirements-bigcodebench.txt ./
RUN pip install -r requirements.txt

# Libraries for BigCodeBench tasks (about 2 GB). Build with INSTALL_BIGCODEBENCH=false for a small image.
ARG INSTALL_BIGCODEBENCH=true
RUN if [ "$INSTALL_BIGCODEBENCH" = "true" ]; then pip install -r requirements-bigcodebench.txt; fi

COPY sandbox/sandbox_server ./sandbox_server
RUN useradd --system --uid 10004 --create-home sandbox
USER sandbox

ENV SANDBOX_PORT=8080 SANDBOX_WORK_ROOT=/work
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).status == 200 else 1)"
CMD ["python", "-m", "sandbox_server.server"]
