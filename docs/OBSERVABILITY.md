# Observability with OpenLIT

Conformance and OpenLIT run as one stack. Conformance decides what may reach a model and records the governance view: who, which tool, what sensitive data, what the policy did. OpenLIT, an open source observability platform for AI applications (Apache 2.0, https://github.com/openlit/openlit), gives the engineering view: traces, latency, tokens, cost per model and per tool, evaluations, prompt management and GPU monitoring.

Every interaction the gateway handles becomes an OpenTelemetry trace in OpenLIT, with the policy decision attached. The console links each interaction to its trace, and the trace links back to the console.

```mermaid
flowchart LR
    T["AI tool<br/>(optionally instrumented with the OpenLIT SDK)"] -- "request + traceparent" --> G["Conformance gateway"]
    G -- "masked request + compliance token" --> M["Model provider"]
    G -- "record (redacted)" --> P[("Postgres")]
    G -- "OTLP span: gen_ai.* + conformance.*" --> O["OpenLIT<br/>otlp receiver :4318"]
    T -. "application spans (OTLP)" .-> O
    O --> C[("ClickHouse")]
    P --> UI["Conformance console :8080"]
    C --> OL["OpenLIT UI :3000"]
    UI <-- "Open in OpenLIT / conformance.url" --> OL
```

## What is in the stack

| Service | Image | Purpose |
|---|---|---|
| `openlit` | `conformance-openlit:2.2.0`, built from `deploy/openlit` | OpenLIT UI as "Conformance Observability" (port 3000) and the OTLP receiver (4317 gRPC, 4318 HTTP) |
| `clickhouse` | `clickhouse/clickhouse-server:24.4.1` | Trace and metric storage for OpenLIT |
| `nats` | `nats:2.10-alpine` | Internal message bus between OpenLIT's receiver and its engine |

Their configuration files are in `deploy/openlit/`, taken from the OpenLIT repository. See [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

### The Conformance build of OpenLIT

OpenLIT's web interface is rebuilt so that it looks and works like part of Conformance:

- the Conformance logo and name, the teal accent, IBM Plex fonts and a dark navigation rail, in light and dark mode
- the navigation starts with what people use every day: Overview, Traces, Costs, Models, Evaluations, Alerts, Dashboards, and **AI governance**, which opens the Conformance console. The other OpenLIT tools are under **More tools**
- no external links: no founder card or call button, no links to OpenLIT documentation or GitHub, no "Ask Otter" button in the header (the assistant is under More tools, Assistant)
- "OpenLIT 2.2.0" stays visible under the name in the navigation, as attribution

Only the web interface changes. The OTLP receiver, the realtime engine, the database schema and the APIs are the official OpenLIT 2.2.0 image, so SDKs and integrations behave exactly as documented by OpenLIT.

The changes are a patch, `deploy/openlit/conformance.patch`, plus fonts and the icon in `deploy/openlit/brand/`. `deploy/openlit/Dockerfile` clones OpenLIT at the release tag, applies the patch, builds the interface and puts it into the official image. Docker Compose does this on the first `docker compose up -d --build`: it takes about 10 minutes and needs about 4 GB of memory and access to github.com, ghcr.io and the npm registry. Later starts reuse the image.

To move to a newer OpenLIT release, change `OPENLIT_VERSION` in the Dockerfile and the base image tag, check that the patch still applies (`git apply --check`), and adjust it where OpenLIT changed those files.

OpenLIT keeps its own sign-in. The first account is `user@openlit.io` with the password `openlituser`. Change it in OpenLIT's settings before anyone else can reach port 3000, or configure Microsoft Entra ID or Okta sign-in with the `AZURE_AD_*` or `OKTA_*` settings in `.env`.

## What each trace contains

One span per interaction, named `chat <model>`, with the tool as the service:

| Resource attribute | Value |
|---|---|
| `service.name` | The tool's identifier, for example `support-desk`. Each tool is its own service in OpenLIT |
| `service.namespace` | `conformance` |
| `deployment.environment` | `OTEL_DEPLOYMENT_ENVIRONMENT` |

| Span attribute | Value |
|---|---|
| `gen_ai.operation.name`, `gen_ai.system`, `gen_ai.provider.name` | `chat`, and the provider (`openai`, `anthropic`) |
| `gen_ai.request.model`, `gen_ai.response.model` | Requested and served model |
| `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cost` | Tokens and the estimated cost in USD, from the same price table as the console |
| `gen_ai.request.is_stream` | Whether the answer was streamed |
| `gen_ai.input.messages`, `gen_ai.output.messages` | The redacted prompt and answer, as stored by Conformance. Omitted with `OTEL_EXPORT_CONTENT=none` |
| `gen_ai.user.name` | Internal user ID, or the email address with `OTEL_EXPORT_USER=email`. Omitted with `none` |
| `conformance.action` | `allowed`, `masked` or `blocked` |
| `conformance.would_action` | In monitor mode, what enforcement would have done |
| `conformance.policy`, `conformance.policy_mode` | Policy name and `monitor` or `enforce` |
| `conformance.findings`, `conformance.findings_new` | Sensitive items in the request, and how many were new for this person |
| `conformance.severity`, `conformance.categories` | Highest severity and the categories found |
| `conformance.source` | `gateway`, or the connector for observed tools such as Microsoft 365 Copilot |
| `conformance.host_app` | For Copilot, the Microsoft 365 application (Teams, Word, Outlook) |
| `conformance.overhead_ms` | Time the gateway itself added |
| `conformance.request_id`, `conformance.url` | Interaction ID and a link to it in the console |
| `http.response.status_code` | Status returned to the tool |

A blocked request has a `conformance.blocked` event and status `ERROR`, and carries no content. Requests that fail at the provider also have status `ERROR`.

Interactions imported by the Copilot connectors are exported too, with their original timestamps, so OpenLIT shows governed and observed tools side by side.

## Tracing an application end to end

When a tool sends a W3C `traceparent` header, the gateway span becomes a child of the tool's own trace. A tool instrumented with the OpenLIT SDK then shows one trace containing its own steps (retrieval, tool calls, its LLM call) and, inside it, the gateway's decision.

The OpenLIT SDK records spans but does not add `traceparent` to outgoing HTTP calls. Add it with OpenTelemetry's propagator:

```python
from opentelemetry import propagate

headers = {"X-End-User": user_email}
propagate.inject(headers)
client.chat.completions.create(model=..., messages=..., extra_headers=headers)
```

`examples/openlit_app.py` is a complete example. Applications send their own spans to OpenLIT on port 4318 (`OTLP_ENDPOINT=http://<server>:4318`).

The gateway also forwards `traceparent` to the model provider, so a self-hosted model that is instrumented joins the same trace.

## Privacy

The export follows the same rules as the Conformance database:

- Prompts and answers leave the gateway only in redacted form, with every detected value replaced by its placeholder. `OTEL_EXPORT_CONTENT=none` exports no text at all.
- Users are exported as an internal pseudonymous ID by default. Only `OTEL_EXPORT_USER=email` exports email addresses.
- Blocked requests are exported without content.
- The OpenLIT SDK in your own applications should run with `capture_message_content=False`, as in the example, because the gateway already exports the redacted version. Otherwise the application exports the original text before the gateway has masked it.

## Delivery and failure behaviour

- Spans are batched and sent off the request path. A slow or unavailable OpenLIT never delays or fails a request.
- If OpenLIT cannot be reached, spans are kept in a queue of up to 50,000 and re-sent every 15 seconds. The gateway log shows one warning when delivery stops and one message when it resumes.
- **Settings, Observability** in the console shows the endpoint, the number of traces exported, the queue, anything dropped, and the last error.
- Traces in OpenLIT are a copy. The record of truth, with the signed ledger, stays in Conformance. Losing OpenLIT's data loses dashboards, not audit evidence.

## Configuration

| Setting | Default | Meaning |
|---|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://openlit:4318` | OTLP/HTTP endpoint. Empty switches the export off |
| `OTEL_EXPORTER_OTLP_HEADERS` | empty | Extra headers, for example `authorization=Bearer <token>` for a hosted backend |
| `OTEL_EXPORT_CONTENT` | `redacted` | `redacted` or `none` |
| `OTEL_EXPORT_USER` | `id` | `id`, `email` or `none` |
| `OTEL_DEPLOYMENT_ENVIRONMENT` | `demo` (Compose), `production` (pilot override) | Shown as the environment in OpenLIT |
| `OPENLIT_URL` | `http://localhost:3000` | The address people use for OpenLIT. Used for links from the console and as OpenLIT's own sign-in URL |
| `OPENLIT_PORT`, `OTLP_GRPC_PORT`, `OTLP_HTTP_PORT` | 3000, 4317, 4318 | Published ports |
| `OPENLIT_DB_PASSWORD` | `OPENLIT` | ClickHouse password. Change before the first start |
| `NATS_RECEIVER_PASSWORD`, `NATS_ENGINE_PASSWORD` | placeholders | Internal NATS credentials. Change before the first start |
| `OPENLIT_BASE_IMAGE` | `ghcr.io/openlit/openlit:2.2.0` | The official image the Conformance build starts from. Point it at a mirror where ghcr.io is not reachable |

### Using another backend

The export is plain OTLP with the GenAI conventions, so any OpenTelemetry backend works: Grafana Tempo, Jaeger, Datadog, Honeycomb, an OpenTelemetry Collector. Point `OTEL_EXPORTER_OTLP_ENDPOINT` at it, add authentication with `OTEL_EXPORTER_OTLP_HEADERS`, and leave out the three OpenLIT services:

```bash
docker compose up -d --scale openlit=0 --scale clickhouse=0 --scale nats=0
```

### Without OpenLIT

Set `OTEL_EXPORTER_OTLP_ENDPOINT=` (empty) and scale the three services to zero as above. Conformance works fully without them. The Trace section of an interaction and the OpenLIT links then disappear.

## Operating OpenLIT

| Task | How |
|---|---|
| Backup | The `clickhouse-data` volume holds traces. `openlit-data` holds OpenLIT's users, prompts and settings |
| Retention | OpenLIT's ClickHouse tables keep traces for 730 hours (about 30 days). Change the table TTL in ClickHouse if you need longer |
| Memory | Plan 1.5 GB for the three services. Idle, ClickHouse uses about 300 MB and OpenLIT about 100 MB |
| Upgrade | See "The Conformance build of OpenLIT" above. Read the OpenLIT release notes first |
| TLS | Put port 3000 behind your reverse proxy like the console, and set `OPENLIT_URL` to the HTTPS address. Keep 4317 and 4318 internal or restrict them to the application network |
