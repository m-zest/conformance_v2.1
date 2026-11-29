# Conformance Router evaluation runner. Used by docker-compose.routing.yml (profile eval).
# The code and data are mounted from ./eval, so the cache and reports land in the repository.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MPLCONFIGDIR=/tmp/matplotlib

COPY eval/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && useradd --system --uid 10005 --create-home eval
USER eval
WORKDIR /eval
ENTRYPOINT ["python", "-m", "conformance_eval"]
