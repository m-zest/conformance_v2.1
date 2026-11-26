# Conformance

AI usage governance for companies: one gateway that every AI request passes through, one console that shows who used which tool, what sensitive data was involved and what the policy did about it, and built-in AI observability from OpenLIT for traces, latency, tokens and cost.

Conformance does four things:

1. **Governs** the AI tools you can route: internal applications, Claude Code, Codex and anything else that speaks the OpenAI or Anthropic API. Requests are scanned inline and logged, masked or blocked according to policy.
2. **Observes** the AI tools you cannot route: Microsoft 365 Copilot and GitHub Copilot. Their vendor logs are imported and, where content is available, scanned with the same detectors.
3. **Proves** what happened: every interaction is written to a signed, hash-chained ledger, and every forwarded request carries a signed compliance token that downstream services can verify.
4. **Traces** every interaction in Conformance Observability, a build of the open source OpenLIT platform with the Conformance look and navigation, running in the same stack. Each trace carries the policy decision, and the console links straight to it.

Around this sits an **AI inventory** with a review by Security, Privacy, Legal and Architecture. Employees request a tool on a public form, reviewers decide in a simple portal without a console account, and the requester follows the review on a private page.

![Overview](docs/images/overview.png)

| Sample internal tool: masked and blocked requests | Interaction detail: redacted prompt and findings |
|---|---|
| ![Sample tool](docs/images/sample-tool.png) | ![Interaction](docs/images/interaction.png) |
| **The same interaction in Conformance Observability (OpenLIT)** | **AI inventory with four review teams** |
| ![OpenLIT trace](docs/images/openlit-trace.png) | ![AI inventory](docs/images/inventory.png) |
| **Review portal for the teams, no account needed** | **The requester's private page** |
| ![Review portal](docs/images/review-portal.png) | ![Requester page](docs/images/request-track.png) |
| **Alert inbox** | **Copilot oversight** |
| ![Alerts](docs/images/alerts.png) | ![Copilot](docs/images/copilot.png) |

## Contents

- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Try it in ten minutes](#try-it-in-ten-minutes)
- [Connect a real internal tool](#connect-a-real-internal-tool)
- [What is in the box](#what-is-in-the-box)
- [Documentation](#documentation)
- [Production checklist](#production-checklist)
- [Verification status](#verification-status)
- [Repository layout](#repository-layout)

## How it works

```mermaid
flowchart TB
    subgraph tools["AI tools"]
        A["Internal applications"]
        B["Claude Code, Codex"]
        C["Microsoft 365 Copilot"]
        D["GitHub Copilot"]
    end

    subgraph gw["Conformance gateway"]
        I["1. Identify caller and user"]
        S["2. Scan: patterns, secrets, injection, NER, guard model"]
        P["3. Apply policy: log, mask or block"]
        T["4. Sign compliance token"]
        I --> S --> P --> T
    end

    A -- "base URL = gateway" --> I
    B -- "base URL = gateway" --> I
    T -- "request + signed token" --> M["Model provider or self-hosted model"]
    C -. "Graph interaction export" .-> X["Connectors"]
    D -. "seat and usage reports" .-> X
    P --> R["Recorder"]
    X --> R
    R --> L[("Ledger and findings")]
    R --> N["Alerts: Slack, Teams, webhook, email"]
    R -- "OpenTelemetry span, redacted" --> O["OpenLIT: traces, cost, evaluations"]
    L --> UI["Console"]
    UI <-. "linked" .-> O
```

A request from a governed tool takes this path:

1. The tool calls the gateway instead of the model provider. This is a one-line change: the base URL.
2. The gateway identifies the application from its key and the employee from the identity the application asserts, from a personal key, or from an SSO token.
3. The detectors scan the request. On a typical prompt this adds 2 to 5 ms.
4. The tool's policy decides per category: ignore, log, mask or block. In monitor mode nothing is changed and the console shows what enforcement would have done.
5. The gateway forwards the (possibly masked) request with a signed token that binds the verdict to the exact bytes sent.
6. The interaction is recorded with redacted text only, chained into the ledger, and evaluated against the alert rules.
7. The same interaction is sent to OpenLIT as an OpenTelemetry trace with the decision attached. If the tool sends a `traceparent` header, the gateway's span joins the tool's own trace.

Tools that cannot be routed are covered by connectors that poll the vendor APIs. They appear in the same console, marked as observed.

## Quick start

Requirements: Docker with the Compose plugin (Compose 2.24 or newer), about 6 GB of free memory and 8 GB of disk.

There are two ways to run it:

| | Demo | Live |
|---|---|---|
| Purpose | See every screen filled in | Use it for real and watch what happens |
| Data | A fictional company with 36 people and two weeks of generated history | 4 employees, 1 chatbot, 10 AI inventory use cases. Everything else comes from real use |
| Model | Simulator, no key needed | Your provider: Groq or Gemini free tier, OpenAI, Azure OpenAI, or a local model |
| Copilot | Simulated | Not connected unless you have the licences |
| Start | `docker compose up -d --build` | `./scripts/setup-live.sh`, then `docker compose up -d --build`. See [docs/LIVE.md](docs/LIVE.md) |

The rest of this section describes the demo.

```bash
git clone https://github.com/m-zest/conformance_v2.1.git
cd conformance_v2.1
docker compose up -d --build
```

The first build takes 10 to 15 minutes, most of it for the Conformance build of OpenLIT. The first start then loads two weeks of synthetic demo activity and sends it to OpenLIT, which takes about a minute. Check progress with `docker compose ps`: the stack is ready when `gateway` and `openlit` are healthy.

| What | Address | Notes |
|---|---|---|
| Console | http://localhost:8080 | Sign in with `admin@meridian.example` and `ChangeMe-Pilot-2026` |
| Request form | http://localhost:8080/request | For employees, no sign-in |
| Observability (OpenLIT) | http://localhost:3000 | Traces, cost, models, evaluations. Sign in with `user@openlit.io` and `openlituser` |
| Review portal | personal links from AI inventory, Reviewers | For the review teams, no console account |
| Sample internal tool | http://localhost:8090 | A chat assistant that calls the gateway |
| Gateway API | http://localhost:8000 | What AI tools are pointed at |
| OTLP endpoint | http://localhost:4318 | For applications instrumented with the OpenLIT SDK |
| Simulator | http://localhost:9000 | Stand-in for the model provider and the vendor APIs |

On a server, replace `localhost` with the server address and set `DASHBOARD_URL`, `GATEWAY_PUBLIC_URL` and `OPENLIT_URL` in `.env` accordingly, or forward the ports over SSH as shown in [docs/TESTING.md](docs/TESTING.md#1-start-the-stack).

No model provider key is needed for the demo. The simulator answers in place of a real model and echoes what it received, so you can see exactly what was masked.

To stop: `docker compose down`. To delete all data: `docker compose down -v`.

For a pilot without the demo content, the simulator and the sample tool, use the override file `docker-compose.pilot.yml` as described in [docs/INSTALL.md](docs/INSTALL.md#4-from-demo-to-pilot).

## Try it in ten minutes

1. **Open the sample tool** at http://localhost:8090. Pick an employee in "Signed in as" and click the sample prompts on the left:
   - *A normal question* is forwarded unchanged.
   - *Customer card and IBAN* is masked. The reply shows that the model received `[CREDIT_CARD_1]` and `[IBAN_1]` instead of the real values.
   - *A cloud access key* is blocked. The request never leaves the gateway.
   - *Confidential project* and *Prompt injection* are forwarded and raise alerts.
2. **Open the console** at http://localhost:8080.
   - **Activity** shows your requests at the top. Click one to see the redacted prompt, the findings and the ledger entry. **Open trace** shows the same interaction as a trace, with tokens, cost and the policy decision.
   - **Alerts** shows the alerts your prompts raised. Open one, add a note and resolve it.
   - **People** ranks employees by risk. Open a person to see their history.
   - **Policies** has a "Test a prompt" box: paste any text to see what the detectors find and what each policy would do, without storing anything.
   - **Copilot** shows the Microsoft 365 Copilot and GitHub Copilot views, fed by the simulator in demo mode.
   - **Audit** has "Verify ledger", which recomputes the whole hash chain.
   - **AI inventory** lists every AI use case with each review team's decision and its live usage. "AI in use without approval" shows tools that have traffic but no approved use case.
3. **Submit a request as an employee** at http://localhost:8080/request (no login). The confirmation gives a private link to follow the request. In the console, **AI inventory**, **Reviewers**, add a reviewer for Privacy and open their link: the request waits there. Request changes with a note, and the requester's page shows the note and lets them reply.
4. **From the command line**, `./scripts/send-examples.sh` sends the same kinds of request with curl and prints the gateway's decision headers. The last step calls the model provider directly, without the gateway, and is rejected because it carries no compliance token.
5. **Switch a policy to monitor mode** under Policies and repeat a sample prompt. It is now forwarded unchanged and reported as "Would mask" or "Would block". This is how a rollout starts.
6. **Open Observability** at http://localhost:3000, then **Traces**. Each tool is a service, and every interaction has its tokens, cost, latency and `conformance.*` attributes. **Costs** and **Models** show spend per model and tool, and **AI governance** goes back to the console.

[docs/TESTING.md](docs/TESTING.md) is the complete test plan: automated tests, every API call, each console page, the OpenLIT integration, a real application, real providers, notifications, the audit tamper test and a load test.

## Connect a real internal tool

1. Put your provider details in `.env` (copy `.env.example`), for example:

   ```bash
   OPENAI_BASE_URL=https://api.openai.com/v1
   OPENAI_API_KEY=<your provider key>
   ```

   Azure OpenAI, Anthropic and self-hosted OpenAI-compatible servers are configured the same way. Restart with `docker compose up -d`.
2. In the console, open **Tools**, choose **Register tool**, and assign the "Monitor only" policy.
3. Open the tool, create a key and copy it. It is shown once.
4. In your tool, change two values:

   ```text
   before:  base_url = https://api.openai.com/v1      api_key = <provider key>
   after:   base_url = http://<gateway>:8000/v1       api_key = <gateway key>
   ```

5. Have the tool send the signed-in user with each call:

   ```text
   X-End-User: name@company.com
   X-End-User-Name: Full Name          (optional)
   X-End-User-Team: Department         (optional)
   ```

That is the whole integration. `sdk/examples/internal_tool_openai.py` shows it with the OpenAI SDK, `examples/openlit_app.py` adds OpenLIT tracing across the application and the gateway, and `demo-app/app.py` is a complete working tool. Users do not get keys and do not notice the gateway unless a request is blocked.

Examples for Node.js, the Anthropic SDK, LangChain and Claude Code are in [docs/TESTING.md](docs/TESTING.md#6-a-real-application). Every endpoint and header is in [docs/API.md](docs/API.md).

For Claude Code, Codex, Microsoft 365 Copilot and GitHub Copilot see [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## What is in the box

| Area | What you get |
|---|---|
| Gateway | OpenAI chat completions, OpenAI responses and Anthropic messages endpoints, with streaming |
| Detection | Checksum-validated PII patterns, credential formats with an entropy check, prompt injection heuristics, custom terms, optional Presidio NER, optional Llama Guard |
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
| Console | Overview, alerts, activity, people, tools, Copilot, AI inventory, policies, audit, settings. Light and dark themes, works on a phone |
| Operations | Docker Compose, Postgres, non-root containers, health checks, JSON logs, additive schema migration, retention, role-based access, load test script |

## Documentation

| Document | Read it when |
|---|---|
| [docs/LIVE.md](docs/LIVE.md) | You run the live installation: what is real, what to try, what it catches and what it does not |
| [docs/TESTING.md](docs/TESTING.md) | You want to check that everything works: demo, API, console, OpenLIT, a real application, real providers, load |
| [docs/INSTALL.md](docs/INSTALL.md) | You are installing on a server, configuring it, or moving from demo to pilot |
| [docs/API.md](docs/API.md) | You are calling the gateway or the console API |
| [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) | You want to know what is sent to OpenLIT, how to trace an application end to end, or how to use another backend |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | You want to understand the components, data model and security design |
| [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) | You are connecting an internal tool, Claude Code, Codex, Microsoft 365 Copilot or GitHub Copilot |
| [docs/DETECTION.md](docs/DETECTION.md) | You want to know what is detected and how, including regex versus Llama Guard, and how to tune it |
| [docs/PILOT.md](docs/PILOT.md) | You are planning the pilot: phases, roles, success criteria, legal prerequisites |
| [docs/ROADMAP.md](docs/ROADMAP.md) | You want to know what is deliberately not built yet, including TEE and HSM support |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | You need the licenses of OpenLIT and the other bundled software |

## Production checklist

Before real users are connected:

- `DEMO_MODE=false` and `DEMO_SEED=false`, started from empty volumes with `docker-compose.pilot.yml`
- Strong `ADMIN_PASSWORD`, `SECRET_KEY`, `POSTGRES_PASSWORD`. The gateway refuses to start with the default admin password outside demo mode
- OpenLIT: change the `user@openlit.io` password or configure Microsoft Entra ID or Okta sign-in, and change `OPENLIT_DB_PASSWORD`, `NATS_RECEIVER_PASSWORD`, `NATS_ENGINE_PASSWORD`
- TLS in front of the console, the gateway and OpenLIT, with `BIND_ADDRESS=127.0.0.1`
- Prompt storage and export agreed with your privacy officer: `STORE_PROMPTS`, `RETENTION_DAYS`, `OTEL_EXPORT_CONTENT`, `OTEL_EXPORT_USER`
- Backups of `pgdata` and `gateway-data`, a scheduled `verify-ledger`, and a tested notification channel

The full list, with how to check each item, is in [docs/TESTING.md](docs/TESTING.md#12-before-real-users).

## Verification status

What has been verified in this repository and what has not:

| Item | Status |
|---|---|
| Backend test suite (`make test`, 51 tests) | Passing. Covers detection (including health information written as text), the proxy path on all three protocols, streaming, policies, keys, alerts, ledger tamper detection, both connectors against the simulator, the AI inventory, request form, review portal and requester links (including invalid, renewed and revoked links), trace export with the retry queue, and the schema migration |
| Full Docker Compose stack | Built and run end to end from empty volumes on Linux, including OpenLIT, the sample tool and the console. Every interaction arrived in OpenLIT (4,024 recorded, 4,024 traces) |
| Conformance build of OpenLIT | `deploy/openlit/Dockerfile` built from a fresh clone of OpenLIT 2.2.0 with the patch applied, and run in the stack: login, overview, traces, costs, models and the link to the console checked in light and dark mode |
| OpenLIT integration | Run against OpenLIT 2.2.0: traces grouped by tool with tokens and cost, redacted prompts, the deep link from the console, and one joined trace from an application instrumented with the OpenLIT SDK. Traces sent while OpenLIT was down were delivered when it came back |
| Throughput | `scripts/loadtest.py` on a 4-vCPU machine running the whole stack: about 86 requests per second at 30 concurrent requests, p50 262 ms, p95 850 ms, against the simulator |
| Named entity detection | Run with Presidio and `en_core_web_sm` |
| Real model providers | Run against a self-hosted OpenAI-compatible server (Llama 3.1 8B in Ollama). Not yet run against the live OpenAI, Azure or Anthropic APIs |
| Microsoft 365 Copilot connector, live mode | Written against the Microsoft Graph documentation and tested against the simulator. Not yet run against a real tenant |
| GitHub Copilot connector, live mode | Same: tested against the simulator only. GitHub revised its Copilot metrics API in 2026, so check the report path against the current REST reference (see the integrations guide) |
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
demo/           Synthetic roster, prompt corpus and value generators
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
