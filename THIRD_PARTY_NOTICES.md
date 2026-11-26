# Third-party notices

Conformance is licensed under the Apache License 2.0. It runs alongside, and includes configuration from, the following third-party software.

## OpenLIT

- Project: https://github.com/openlit/openlit
- License: Apache License 2.0
- Copyright: the OpenLIT authors

Used as the observability service in `docker-compose.yml` (image `ghcr.io/openlit/openlit`, unmodified).

The following files are copied from the OpenLIT repository, version 2.2.0, and are distributed under the Apache License 2.0:

| File | Origin in the OpenLIT repository |
|---|---|
| `deploy/openlit/clickhouse-config.xml` | `assets/clickhouse-config.xml` |
| `deploy/openlit/clickhouse-init.sh` | `assets/clickhouse-init.sh` |
| `deploy/openlit/nats.conf` | `assets/nats.conf` |

## Services run from public images

| Software | Image | License |
|---|---|---|
| PostgreSQL | `postgres:16-alpine` | PostgreSQL License |
| ClickHouse | `clickhouse/clickhouse-server:24.4.1` | Apache License 2.0 |
| NATS | `nats:2.10-alpine` | Apache License 2.0 |
| Ollama (optional) | `ollama/ollama` | MIT License |
| Llama Guard 3 (optional model) | downloaded by Ollama | Llama 3 Community License |

## Libraries

Python and JavaScript dependencies are listed in `backend/requirements.txt`, `simulator/requirements.txt`, `demo-app/requirements.txt` and `frontend/package.json`, each under its own license. Notable ones:

| Library | License |
|---|---|
| OpenTelemetry Python SDK and OTLP exporter | Apache License 2.0 |
| Microsoft Presidio | MIT License |
| spaCy and `en_core_web_sm` | MIT License |
| FastAPI, SQLAlchemy, httpx | MIT License |
| React, React Router | MIT License |
| Lucide icons | ISC License |
| IBM Plex Sans and IBM Plex Mono fonts | SIL Open Font License 1.1 |
