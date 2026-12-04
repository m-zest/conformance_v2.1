<p align="center">
  <img src="docs/brand/conformance-mark.svg" width="72" height="72" alt="Conformance">
</p>

<h1 align="center">Conformance</h1>

<p align="center">
  <strong>AI governance for companies: control what goes into AI tools, see who uses them, and prove it.</strong>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="docs/LIVE.md">Live installation</a> ·
  <a href="docs/TESTING.md">Testing guide</a> ·
  <a href="docs/API.md">API</a> ·
  <a href="docs/SUSTAINABILITY.md">Sustainability</a>
</p>

---

Employees use AI tools every day: internal chatbots, coding assistants, Microsoft 365 Copilot. Each request can carry customer data, credentials or confidential plans to an outside provider. Conformance puts one gateway in front of those requests and one console behind them:

| | |
|---|---|
| **Govern** | Every request from a connected tool passes the gateway. Card numbers, IBANs, national IDs, health information and credentials are found and masked or blocked before they leave the company, according to a policy per tool |
| **Observe** | Tools that cannot be routed, Microsoft 365 Copilot and GitHub Copilot, are imported from the vendors' logs and scanned with the same detectors |
| **Prove** | Every interaction is recorded in redacted form in a signed, hash-chained ledger. Every forwarded request carries a signed compliance token |
| **Trace** | Every interaction is a trace in Conformance Observability (built on OpenLIT): model, tokens, latency and cost, with the policy decision attached |
| **Measure** | Energy use and location-based CO₂e of every request, by tool, team, model and AI use case, each figure labelled with its method and sources, ready for climate reporting |
| **Approve** | An AI inventory with a review by Security, Privacy, Legal and Architecture. Employees request tools on a form, reviewers decide in a portal without an account, requesters follow the review on a private page |

![Overview](docs/images/overview.png)

## Contents

- [Architecture](#architecture)
- [Screens](#screens)
- [Quick start](#quick-start)
- [Connect a tool](#connect-a-tool)
- [Sustainability](#sustainability)
- [What is in the box](#what-is-in-the-box)
- [Documentation](#documentation)
- [Production checklist](#production-checklist)
- [Verification status](#verification-status)
- [Repository layout](#repository-layout)

## Architecture

```mermaid
flowchart LR
    subgraph people["People"]
        direction TB
        EMP["Employees"]
        REV["Review teams<br/>Security, Privacy, Legal, Architecture"]
        GOVT["Governance team"]
    end

    subgraph tools["AI tools"]
        direction TB
        APP["Internal applications<br/>chatbots, assistants"]
        DEVT["Claude Code, Codex"]
        M365["Microsoft 365 Copilot"]
        GHC["GitHub Copilot"]
    end

    subgraph conformance["Conformance"]
        direction TB
        GW["Gateway<br/>identify · detect · decide · sign"]
        REC["Recorder<br/>redact · ledger · alert rules"]
        CON["Connectors"]
        PG[("PostgreSQL<br/>interactions · findings · ledger<br/>policies · AI inventory")]
        WEB["Console<br/>request form · review portal"]
    end

    subgraph observability["Conformance Observability"]
        direction TB
        OL["OpenLIT<br/>traces · cost · models · evaluations"]
        CH[("ClickHouse")]
    end

    LLM["Model providers<br/>OpenAI · Azure · Anthropic · Groq<br/>or self-hosted"]
    OUT["Slack · Teams · email · SIEM"]

    EMP --> APP
    EMP --> DEVT
    APP -- "gateway URL, key,<br/>signed-in user" --> GW
    DEVT --> GW
    GW -- "masked request,<br/>compliance token" --> LLM
    M365 -. "interaction export" .-> CON
    GHC -. "usage reports" .-> CON
    GW --> REC
    CON --> REC
    REC --> PG
    REC --> OUT
    REC -- "OTLP span, redacted" --> OL
    OL --> CH
    PG --> WEB
    GOVT --> WEB
    REV -- "personal link" --> WEB
    EMP -- "request form" --> WEB
    WEB <-. "linked records" .-> OL
```

### What happens to one request

1. **Connect.** The tool calls the gateway instead of the provider: a different base URL and a gateway key. It sends the signed-in user in `X-End-User`.
2. **Identify.** The gateway resolves the tool from its key and the employee from the asserted user, a personal key, or an SSO token.
3. **Detect.** Pattern detectors with checksums, credential formats, prompt injection heuristics, health information, custom terms and named entities scan the request. Typical cost: a few milliseconds.
4. **Decide.** The tool's policy acts per category: log, mask or block. In monitor mode nothing changes and the record shows what enforcement would have done.
5. **Forward.** The masked request goes to the provider with an ES256 compliance token bound to the exact bytes sent. The answer streams back unchanged.
6. **Record.** Off the request path, the interaction is stored in redacted form, appended to the signed ledger, checked against the alert rules, given its energy and CO₂e figure, and exported to Observability as a trace.
7. **Review.** The console shows it under Activity, People, Alerts and Overview, each linked to the record, the ledger entry and the trace.

### Containers

| Container | Role | Port |
|---|---|---|
| `gateway` | Gateway API (`/v1`), console API (`/api`), recorder, alert engine, connectors, retention | 8000 |
| `dashboard` | Console, request form and review portal (nginx), proxies `/api` to the gateway | 8080 |
| `postgres` | Conformance database | internal |
| `openlit` | Conformance Observability: web interface and OTLP receiver | 3000, 4317, 4318 |
| `clickhouse`, `nats` | Trace storage and message bus for Observability | internal |
| `demo-app` | Sample internal chatbot, connected like any company tool | 8090 |
| `ollama` | Optional: Llama Guard and local models | internal |
| `power-sampler` | Optional: reads NVIDIA GPU power for measured energy figures (`docker-compose.gpu.yml`) | internal |
| `simulator` | Demo only: stand-in for the model provider and the vendor APIs | 9000 |

### Security design

- Provider keys live only in the gateway. Tools and people receive gateway keys, stored hashed and revocable.
- Sensitive values are never stored, exported or sent in notifications. Records hold redacted text, repeats are recognised by keyed fingerprints.
- The ledger chains every interaction and administrative change with SHA-256 and signs it with ECDSA P-256. Tampering is detected on verification.
- The compliance token lets self-hosted models and internal services refuse traffic that bypassed the gateway.
- Reviewer and requester links are HMAC-signed, kept in the URL fragment so they never reach server logs, and revocable.
- The console uses signed HttpOnly session cookies, role-based access (admin, analyst, auditor) and logs every administrative action.

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) has the data model, the request sequence and the scaling notes.

## Screens

| Sample internal tool: masked and blocked requests | Interaction: redacted prompt, findings, ledger, trace |
|---|---|
| ![Sample tool](docs/images/sample-tool.png) | ![Interaction](docs/images/interaction.png) |
| **The same interaction in Observability** | **AI inventory with four review teams** |
| ![Observability trace](docs/images/openlit-trace.png) | ![AI inventory](docs/images/inventory.png) |
| **Review portal, no account needed** | **The requester's private page** |
| ![Review portal](docs/images/review-portal.png) | ![Requester page](docs/images/request-track.png) |
| **Alert inbox** | **Copilot oversight** |
| ![Alerts](docs/images/alerts.png) | ![Copilot](docs/images/copilot.png) |

## Quick start

Requirements: Docker with the Compose plugin 2.24 or newer, 8 GB of memory and 30 GB of disk.

| | Demo | Live |
|---|---|---|
| For | Seeing every screen filled in | Using it for real and watching what happens |
| Data | A fictional company with 36 people and two weeks of generated activity | 4 employees, 1 chatbot, 10 AI inventory use cases. Everything else comes from real use |
| Model | Simulator, no key needed | Your provider: Groq or Gemini free tier, OpenAI, Azure OpenAI, or a local model |
| Copilot | Simulated | Not connected until you have the licences |

**Live**, on a server:

```bash
git clone https://github.com/m-zest/conformance_v2.1.git && cd conformance_v2.1
./scripts/setup-live.sh
docker compose up -d --build
```

The script asks a few questions, writes `.env` with strong random secrets and prints the administrator password. [docs/LIVE.md](docs/LIVE.md) explains what to try and what to expect.

**Demo**, on a laptop:

```bash
git clone https://github.com/m-zest/conformance_v2.1.git && cd conformance_v2.1
docker compose up -d --build
```

Sign in to the console with `admin@meridian.example` / `ChangeMe-Pilot-2026`.

The first build takes 10 to 15 minutes, mostly for the Conformance build of OpenLIT. The stack is ready when `docker compose ps` shows `gateway` and `openlit` as healthy.

| Address | What |
|---|---|
| http://localhost:8090 | Sample chatbot |
| http://localhost:8080 | Console |
| http://localhost:8080/request | Request form for employees |
| http://localhost:3000 | Observability, `user@openlit.io` / `openlituser` |
| http://localhost:8000 | Gateway, the address AI tools use |

On a server, forward the ports over SSH or set `DASHBOARD_URL`, `GATEWAY_PUBLIC_URL` and `OPENLIT_URL` to the server address. [docs/TESTING.md](docs/TESTING.md) walks through every feature.

## Connect a tool

1. In the console, open **Tools**, **Register tool**, and choose a policy. Start with "Monitor only".
2. Open the tool, turn on **Trust the user the tool asserts**, and create a key. It is shown once.
3. Change two settings in the tool and send the signed-in user:

```python
from openai import OpenAI

client = OpenAI(base_url="http://<gateway>:8000/v1", api_key="<gateway key>")
client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[{"role": "user", "content": "Hello"}],
    extra_headers={"X-End-User": "name@company.com"},
)
```

That is the whole integration. The Anthropic SDK, Node.js, LangChain and Claude Code work the same way: see [docs/TESTING.md](docs/TESTING.md#6-a-real-application) and [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md). `examples/openlit_app.py` adds end-to-end tracing across the application and the gateway.

## Sustainability

Conformance calculates the energy use and greenhouse-gas emissions of every request that passes the gateway, so a company can see and report the footprint of its AI use per tool, team, model and AI use case.

**How each figure is made.** The gateway already records the model, the generated tokens and the duration of every request. An installation profile states where each model runs (a cloud region, a provider's data zone, or the company's own servers). From these, each request gets:

| Part | Source |
|---|---|
| Energy | Cloud models: [EcoLogits](https://ecologits.ai), an open-source life-cycle method, from the model's size and the generated tokens, as a low and a high estimate. Open-weight model sizes come from their model cards, linked in every figure. Models on the company's own servers: read from the hardware instead, GPU through NVML and processor and memory through [CodeCarbon](https://docs.codecarbon.io/), times the data centre's overhead (PUE) |
| Grid emission factor | Ember (2026) via Our World in Data, yearly 2025, for the country where the model runs. Optional hourly values from Electricity Maps, or the company's own factor |
| CO₂e | Energy times the grid factor (location-based), plus a share of hardware manufacturing (EcoLogits' hardware data, also for the company's own servers). A market-based figure from the company's electricity contracts is shown next to it where provided |

Every figure is labelled **Measured**, **Estimated**, **Company-provided** or **Can't be estimated**. A request whose inputs are missing (for example Copilot vendor logs without token counts) is counted as a gap with its reason, never filled in. The energy of the machine running Conformance itself is shown as a separate line, "Footprint of this governance platform", never mixed into the requests' figures.

**Readable by anyone.** The Sustainability page leads with three plain sentences (energy with an everyday comparison, emissions as km driven in an average petrol car, the share of requests with a figure), each with the cited conversion factor in its tooltip; bars by team, tool, model and use case with the top 3 highlighted; and a fair comparison of models per 1,000 requests. The page "Where the numbers come from" explains every source and works through one cloud and one local request from the installation's own data, step by step.

**Why it can be relied on.** The method and all data sources are public. Each exported row carries the method, the EcoLogits version, the model-size source, the grid factor with its source and year, and the region, so any figure can be recalculated independently. Recalculations are recorded in the signed audit log.

**Use in reporting.** The figures are location-based activity data for CSRD climate reporting (ESRS E1): a company's own servers fall under Scope 2, cloud AI services under Scope 3. They are estimates with a stated method, not audited figures, and Conformance does not claim compliance. The EU AI Act's energy documentation duty applies to providers of general-purpose AI models, not to companies that use them.

[docs/SUSTAINABILITY.md](docs/SUSTAINABILITY.md) has the methods, the configuration, the limits and the licences of the data used.

## What is in the box

| Area | What you get |
|---|---|
| Gateway | OpenAI chat completions, OpenAI responses and Anthropic messages endpoints, with streaming |
| Detection | Checksum-validated PII patterns, health information written as text, credential formats with an entropy check, prompt injection heuristics, custom terms, Presidio NER, optional Llama Guard |
| Policy | Per-tool policies with an action per category and a monitor or enforce mode. Versioned, with a dry-run bench |
| Identity | Application keys with asserted users, personal keys, OIDC tokens from your identity provider |
| Privacy | Prompts are stored redacted or not at all. Alerts and notifications never contain the sensitive value |
| Alerts | Rules for credentials, sensitive personal data, confidential data, injection and volume. Deduplicated. Slack, Teams, webhook, email |
| Audit | Hash-chained ledger signed with ECDSA P-256, tamper detection, CSV and JSON export, administrative action log |
| Signing | ES256 compliance token bound to the forwarded body, JWKS endpoint, verifier in `sdk/` |
| Copilot | Microsoft 365 Copilot connector with content scanning, GitHub Copilot connector for seats and usage |
| AI inventory | Register of every AI use case with owner, purpose, data used, risk class, and a decision from each review team (Security, Privacy, Legal, Architecture by default). Linked to live usage, with a list of tools in use without approval. CSV export |
| Request form | Public page at `/request` where employees submit an AI tool or use case and describe the personal data involved. They get a private link to follow the review, read the teams' notes and reply |
| Review portal | Each review team member gets a personal link: the requests waiting for their team, the full request, every team's decision, and a form to approve, request changes or reject, with notes they choose to share with the requester. No console account or password. Saved straight into the inventory |
| Observability | OpenLIT in the same stack, rebuilt with the Conformance logo, theme and navigation and without external links: one OpenTelemetry trace per interaction with GenAI attributes (model, tokens, cost) and the decision (`conformance.*`), redacted content only, trace context joined with the calling application, queued and retried when OpenLIT is down. Works with any OTLP backend |
| Sustainability | Energy and location-based CO₂e of every request, by tool, team, model and AI use case. Each figure labelled measured (GPU power sensors), estimated (EcoLogits, as a range), company-provided or not estimable, with the grid factor's source and year. Installation profiles map providers and regions (Bedrock, Azure incl. Data Zone EU and Global, Vertex AI, direct APIs, on-premises) to countries. CSV and JSON export for climate reporting, figures in every OpenLIT trace, audited recalculation |
| Console | Overview, alerts, activity, people, sustainability, tools, Copilot, AI inventory, policies, audit, settings. Light and dark themes, works on a phone |
| Operations | Docker Compose, a live setup script with generated secrets, Postgres, non-root containers, health checks, rotated logs, JSON logs, additive schema migration, retention, role-based access, load test script |

## Documentation

| Document | Read it when |
|---|---|
| [docs/LIVE.md](docs/LIVE.md) | You run the live installation: what is real, what to try, what it catches and what it does not |
| [docs/TESTING.md](docs/TESTING.md) | You want to check that everything works: demo, API, console, OpenLIT, a real application, real providers, load |
| [docs/INSTALL.md](docs/INSTALL.md) | You are installing on a server, configuring it, or moving from demo to pilot |
| [docs/API.md](docs/API.md) | You are calling the gateway or the console API |
| [docs/SUSTAINABILITY.md](docs/SUSTAINABILITY.md) | You want energy and CO₂e figures: what is measured and what is estimated, the profile, limits, and how to read them for CSRD reporting |
| [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) | You want to know what is sent to OpenLIT, how to trace an application end to end, or how to use another backend |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | You want to understand the components, data model and security design |
| [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) | You are connecting an internal tool, Claude Code, Codex, Microsoft 365 Copilot or GitHub Copilot |
| [docs/DETECTION.md](docs/DETECTION.md) | You want to know what is detected and how, including regex versus Llama Guard, and how to tune it |
| [docs/PILOT.md](docs/PILOT.md) | You are planning the pilot: phases, roles, success criteria, legal prerequisites |
| [docs/ROADMAP.md](docs/ROADMAP.md) | You want to know what is deliberately not built yet, including TEE and HSM support |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | You need the licenses of OpenLIT and the other bundled software |

## Production checklist

Before real users are connected:

- A live installation from `./scripts/setup-live.sh` (or `DEMO_MODE=false` and `DEMO_SEED=false` with `docker-compose.pilot.yml`), started from empty volumes
- Strong `ADMIN_PASSWORD`, `SECRET_KEY`, `POSTGRES_PASSWORD`. The gateway refuses to start with the default admin password outside demo mode
- OpenLIT: change the `user@openlit.io` password or configure Microsoft Entra ID or Okta sign-in, and change `OPENLIT_DB_PASSWORD`, `NATS_RECEIVER_PASSWORD`, `NATS_ENGINE_PASSWORD`
- TLS in front of the console, the gateway and OpenLIT, with `BIND_ADDRESS=127.0.0.1`
- Prompt storage and export agreed with your privacy officer: `STORE_PROMPTS`, `RETENTION_DAYS`, `OTEL_EXPORT_CONTENT`, `OTEL_EXPORT_USER`
- A sustainability profile that states where your models run (`profiles/local.yaml`, `SUSTAINABILITY_PROFILE`), and a licence before enabling hourly Electricity Maps data
- Backups of `pgdata` and `gateway-data`, a scheduled `verify-ledger`, and a tested notification channel

The full list, with how to check each item, is in [docs/TESTING.md](docs/TESTING.md#12-before-real-users).

## Verification status

What has been verified in this repository and what has not:

| Item | Status |
|---|---|
| Backend test suite (`make test`, 112 tests) | Passing. Covers detection (including health information written as text), the proxy path on all three protocols, streaming, policies, keys, alerts, ledger tamper detection, both connectors against the simulator, the AI inventory, request form, review portal and requester links (including invalid, renewed and revoked links), trace export with the retry queue, and the schema migration |
| Full Docker Compose stack | Built and run end to end from empty volumes on Linux, including OpenLIT, the sample tool and the console. Every interaction arrived in OpenLIT (4,024 recorded, 4,024 traces) |
| Conformance build of OpenLIT | `deploy/openlit/Dockerfile` built from a fresh clone of OpenLIT 2.2.0 with the patch applied, and run in the stack: login, overview, traces, costs, models and the link to the console checked in light and dark mode |
| OpenLIT integration | Run against OpenLIT 2.2.0: traces grouped by tool with tokens and cost, redacted prompts, the deep link from the console, and one joined trace from an application instrumented with the OpenLIT SDK. Traces sent while OpenLIT was down were delivered when it came back |
| Throughput | `scripts/loadtest.py` on a 4-vCPU machine running the whole stack: about 86 requests per second at 30 concurrent requests, p50 262 ms, p95 850 ms, against the simulator |
| Named entity detection | Run with Presidio and `en_core_web_sm` |
| Live installation | Set up with `scripts/setup-live.sh` on an AWS server and run against Groq (`openai/gpt-oss-20b`): the four starter users chatting through the sample chatbot, masking and blocking before the provider, alerts, review portal and requester page on real data |
| Real model providers | Groq's OpenAI-compatible API, and a self-hosted server (Llama 3.1 8B in Ollama). Not yet run against the OpenAI, Azure or Anthropic APIs directly |
| Microsoft 365 Copilot connector, live mode | Written against the Microsoft Graph documentation and tested against the simulator. Not yet run against a real tenant |
| GitHub Copilot connector, live mode | Same: tested against the simulator only. GitHub revised its Copilot metrics API in 2026, so check the report path against the current REST reference (see the integrations guide) |
| Sustainability calculation | Every method tested: EcoLogits 0.12.0 estimates, published-size estimates, company-provided energy and factors, CPU-only, measured (with a stand-in power sampler), not estimable, missing country, each Azure deployment type, hourly grid (with a stand-in Electricity Maps API) and fallbacks. Totals, breakdowns, export, links to Activity and the audited recalculation tested through the API. Console pages checked in light and dark mode with requests through the bundled simulator |
| Sustainability v2: CodeCarbon, PUE, manufacturing, market-based, platform footprint | 82 sustainability tests: CPU/RAM shares split by time overlap times tokens, measured versus estimated CPU per component, PUE on own-server figures only, manufacturing per GPU-hour and CPU-server hour, market-based factors, the platform footprint kept apart from requests, cited everyday comparisons, worked examples and every exported row recalculating from its own columns. CodeCarbon 3.3.2 itself run in the energy reader's tests and in a local installation on a cloud VM (Intel Xeon, no RAPL counters): CPU power was correctly labelled "estimated by CodeCarbon", memory estimated, readings replaced the pending figures, and the platform meter stored its periods. Screenshots in light and dark mode and on a phone from that installation (requests through the bundled simulator; no invented figures). Not yet run on a server with readable RAPL counters (measured CPU), on a real NVIDIA GPU with the new reader, or as Docker images (no Docker in that environment) |
| Sustainability, live | Run on the live installation (AWS, Groq `openai/gpt-oss-20b`, profile with the world-average grid): past requests recalculated with the audited command, new chatbot messages received figures within seconds, and one stored figure was recalculated independently with EcoLogits and by hand, with identical results (6.69 to 6.99 mWh, 3.129 to 3.270 mg CO₂e). Not yet run on a real NVIDIA GPU with the power sampler, or with the real Electricity Maps API |
| Local models and Llama Guard | Run end to end on an NVIDIA RTX 6000 with `docker-compose.local-llm.yml` and `docker-compose.gpu.yml`: masked values never reached the model, Llama Guard 3 1B classified requests in about 40 ms, and unsafe requests raised alerts that were delivered |

Run the first live connection of each kind with someone who can read the gateway log (`docker compose logs -f gateway`).

## Repository layout

```text
backend/        Gateway and dashboard API (FastAPI, SQLAlchemy)
  app/gateway/      protocol adapters, identity, the proxy path
  app/detection/    detectors and the scan engine
  app/connectors/   Microsoft 365 Copilot and GitHub Copilot
  app/api/          dashboard API
  tests/            pytest suite
frontend/       Console (React, TypeScript, Vite)
simulator/      Mock model provider and mock vendor APIs, for testing only
demo-app/       Sample internal tool
power-sampler/  GPU power sampler (NVML) for measured energy figures
profiles/       Sustainability profiles: where models run, the installation's own figures
demo/           Live starter data (starter.json), synthetic roster, prompt corpus and value generators
sdk/            Compliance token verifier and integration examples
examples/       Application instrumented with the OpenLIT SDK
deploy/openlit/ Conformance build of OpenLIT (patch, brand assets), ClickHouse and NATS configuration
scripts/        Live setup, example requests and the load test
docs/           Guides
latex/          Research papers that preceded this implementation
```

## Development

```bash
pip install -r backend/requirements-dev.txt
make test                       # backend tests, SQLite, no Docker needed

cd frontend && npm install && npm run dev     # console on :5173, proxies /api to :8000
```

## License

Apache 2.0. OpenLIT is Apache 2.0 software by the OpenLIT authors; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
