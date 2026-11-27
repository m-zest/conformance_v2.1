# LiteLLM proxy for Conformance routing. Used only by docker-compose.routing.yml.
# LiteLLM is MIT licensed software by BerriAI (https://github.com/BerriAI/litellm).
# Installed from PyPI with a pinned version, so the image builds where ghcr.io is not reachable.
FROM python:3.12-slim

ARG LITELLM_VERSION=1.109.1
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LITELLM_LOG=WARNING \
    LITELLM_TELEMETRY=False \
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    DISABLE_ADMIN_UI=True

RUN pip install "litellm[proxy]==${LITELLM_VERSION}" \
    && useradd --system --uid 10002 --create-home litellm

USER litellm
WORKDIR /home/litellm
EXPOSE 4000
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --retries=10 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:4000/health/liveliness', timeout=3).status == 200 else 1)"

# The configuration is mounted read-only at /etc/litellm/config.yaml by the compose override.
ENTRYPOINT ["litellm"]
CMD ["--config", "/etc/litellm/config.yaml", "--host", "0.0.0.0", "--port", "4000", "--num_workers", "1"]
