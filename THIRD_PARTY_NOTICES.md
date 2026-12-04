# Third-party notices

Conformance is licensed under the Apache License 2.0. It runs alongside, and includes configuration from, the following third-party software.

## OpenLIT

- Project: https://github.com/openlit/openlit
- License: Apache License 2.0
- Copyright: the OpenLIT authors

Used as the observability service in `docker-compose.yml`. The service image is built by `deploy/openlit/Dockerfile` from the official image `ghcr.io/openlit/openlit:2.2.0` and the OpenLIT 2.2.0 source.

**Modifications.** The web interface (the `src/client` directory of OpenLIT) is changed by `deploy/openlit/conformance.patch`: Conformance name, logo, colours and fonts, including the default colour of dashboards and charts; a reordered navigation with a link to the Conformance console; external links (founder card, call button, documentation, GitHub) removed. The fonts and icon added are in `deploy/openlit/brand/`. Every modified TypeScript file starts with a comment stating that it was modified; in the four bundled dashboard layouts (JSON, which cannot hold comments) only the default colour is changed. The OTLP receiver, the realtime engine, the database schema and the APIs are not modified. The OpenLIT name and version remain visible in the interface. OpenLIT is a trademark of its owners; this build is not endorsed by the OpenLIT project.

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
| EcoLogits (sustainability estimates, unmodified, installed from PyPI) | Mozilla Public License 2.0 |
| NVIDIA Management Library bindings `nvidia-ml-py` (power sampler) | BSD License |
| CodeCarbon 3.3.2 (CPU and RAM energy in the power sampler and platform meter, unmodified, installed from PyPI) | MIT License |
| PyYAML | MIT License |
| IBM Plex Sans and IBM Plex Mono fonts | SIL Open Font License 1.1 |

## Data

| Data | Source | License |
|---|---|---|
| Yearly grid emission factors (`backend/app/sustainability/data/grid_factors.yaml`) | Ember (2026), with processing by Our World in Data, "Lifecycle carbon intensity of electricity generation" | CC BY 4.0 |
| Open-weight model sizes (`backend/app/sustainability/data/models.yaml`) | The model cards linked in the file | Facts cited with their source |
| Everyday comparisons (`backend/app/sustainability/data/equivalents.yaml`): car emissions per km | UK Government, Department for Energy Security and Net Zero, Greenhouse gas reporting conversion factors 2022, processed by Our World in Data | Open Government Licence v3.0; CC BY 4.0 (Our World in Data) |
| Everyday comparisons: electricity demand per person | Ember (2026) and population data, processed by Our World in Data | CC BY 4.0 |
