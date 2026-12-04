# Energy reader: GPU through NVML (needs an NVIDIA GPU and the NVIDIA Container Toolkit), CPU and RAM through
# CodeCarbon (works on any machine; CPU is measured only where Intel RAPL counters are readable).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt && useradd --system --uid 10006 sampler
COPY sampler.py .
USER sampler
EXPOSE 9100
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:9100/healthz', timeout=2)"
CMD ["python", "sampler.py"]
