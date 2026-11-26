# Testing guide

How to check that every part of Conformance works: first with the bundled demo, then through the API, then with a real application, real model providers and real notification channels. Each step lists what to do and what you should see.

## What is real and what is simulated in the demo

| Part | In the demo |
|---|---|
| Gateway: identification, detection, masking, blocking, signing | Real |
| Detectors (patterns, credentials, injection, names, guard model) | Real |
| Policies, alerts, audit ledger, compliance tokens | Real |
| Console, AI inventory, request form | Real |
| OpenLIT (traces, cost, evaluations) | Real |
| Databases (Postgres for Conformance, ClickHouse for OpenLIT) | Real |
| The model that answers | Simulated by default. It echoes what it received, so you can see what was masked. Use local models or a real provider for real answers (section 7) |
| Meridian Group, its 36 employees and two weeks of history | Synthetic, processed by the real detectors |
| Microsoft 365 and GitHub Copilot data | Simulated vendor APIs. The connector code is real |
| Card numbers, IBANs and keys in the samples | Invented, but they pass the same checksum tests as real ones |
| Alert notifications | Really sent, to the simulator's webhook receiver unless you configure Slack, Teams or email |

## 1. Start the stack

```bash
docker compose up -d --build
```

```bash
docker compose ps
```

Wait until `gateway` and `openlit` show `healthy`. The first start takes a few minutes: images are built, and Conformance loads two weeks of demo history and sends it to OpenLIT.

| Address | What | Sign in |
|---|---|---|
| http://localhost:8080 | Conformance console | `admin@meridian.example` / `ChangeMe-Pilot-2026` |
| http://localhost:8080/request | Request form for employees | none |
| http://localhost:3000 | OpenLIT: traces, cost, evaluations | `user@openlit.io` / `openlituser` |
| http://localhost:8090 | Sample internal chatbot | none |
| http://localhost:8000 | Gateway API (what AI tools call) | gateway key |
| http://localhost:9000 | Simulator (model provider and vendor APIs) | none |

On a remote server, forward the ports over SSH:

```bash
ssh -L 8080:127.0.0.1:8080 -L 3000:127.0.0.1:3000 -L 8090:127.0.0.1:8090 -L 8000:127.0.0.1:8000 user@server
```

## 2. Automated tests

```bash
docker run --rm -v "$PWD":/src -w /src/backend python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && python -m pytest -q"
```

Expected: `51 passed`. The suite covers detection (including health information written as text), the live starter data, all three gateway protocols with streaming, masking and blocking, policies, keys, alerts, the ledger with tamper detection, both Copilot connectors, the AI inventory, request form, review portal and requester links, trace export to OpenTelemetry (including the retry queue), and the schema migration.

## 3. The gateway API

### Ready-made examples

```bash
./scripts/send-examples.sh
```

| Example | Expected |
|---|---|
| Normal question | `x-conformance-action: allowed` |
| Card and IBAN | `masked`. The simulated answer shows `[CREDIT_CARD_1]` and `[IBAN_1]` |
| Cloud access key | HTTP 403, `blocked`, message naming the key type |
| Confidential marking | `allowed`, alert raised |
| Prompt injection | `allowed`, alert raised |
| Direct call to the provider | Rejected: no compliance token |

### Individual calls

The demo key is `gw_demo_internal_assistant_local_only`.

Masked request:

```bash
curl -s -D - http://localhost:8000/v1/chat/completions -H "Authorization: Bearer gw_demo_internal_assistant_local_only" -H "X-End-User: elena.marchetti@meridian.example" -H "Content-Type: application/json" -d '{"model":"simulator-small","messages":[{"role":"user","content":"Refund card 4539 1488 0343 6467"}]}'
```

Expected headers: `x-conformance-action: masked`, `x-conformance-findings: 1`, and an `x-conformance-trace-id`.

Streaming:

```bash
curl -sN http://localhost:8000/v1/chat/completions -H "Authorization: Bearer gw_demo_internal_assistant_local_only" -H "Content-Type: application/json" -d '{"model":"simulator-small","stream":true,"messages":[{"role":"user","content":"Say hello"}]}'
```

Expected: a stream of `data:` lines ending with `data: [DONE]`.

Anthropic protocol:

```bash
curl -s http://localhost:8000/v1/messages -H "x-api-key: gw_demo_internal_assistant_local_only" -H "anthropic-version: 2023-06-01" -H "Content-Type: application/json" -d '{"model":"claude-sonnet-4-5","max_tokens":200,"messages":[{"role":"user","content":"My SSN is 123-45-6789"}]}'
```

Expected: a `message` object. The simulated text shows `[US_SSN_1]`.

Wrong key:

```bash
curl -s http://localhost:8000/v1/chat/completions -H "Authorization: Bearer gw_wrong" -d '{}'
```

Expected: `Unknown gateway key`.

The full endpoint list is in [API.md](API.md).

## 4. The console

Open http://localhost:8080 and check each page.

| Page | What to do | Expected |
|---|---|---|
| Overview | Change the time range, hover a chart, click the table icon | Figures and charts update; the table shows the same numbers |
| Activity | Open the top request from step 3 | Redacted prompt with highlighted placeholders, findings, ledger entry, and a Trace section with "Open trace" |
| Alerts | Open an alert, add a note, acknowledge, resolve | The history records each step |
| People | Open a person | Risk score, detected items, tools, alerts |
| Tools | Register a tool, create a key, revoke it | The key is shown once. A call with the revoked key is refused |
| Copilot | Both tabs | Simulated Microsoft 365 and GitHub data |
| AI inventory | Open a use case and record a decision for one team | Decision, history entry, and the overall decision update |
| Policies | Paste text into "Test a prompt" | What each detector finds and what the policy would do |
| Policies | Set Standard to Monitor, resend the card prompt, set it back | Not masked; Activity shows "Would mask" |
| Audit | Verify ledger, then download the export | "The ledger is intact"; a CSV file |
| Settings | Detection layers and Observability | Layers Ready. Observability shows Exporting, with counts |
| Any page | Moon icon in the top bar; narrow the window below 900 px | Dark theme; navigation moves into a menu |

## 5. The OpenLIT integration

1. In Activity, open any interaction and click **Open trace**. OpenLIT opens that trace: model, tokens, cost, duration and service (the tool). Under **Span Attributes** you see `conformance.action`, `conformance.policy`, `conformance.findings`, `conformance.url` (a link back to the console) and the redacted prompt in `gen_ai.input.messages`.
2. In Observability (port 3000), open **Traces**. Every tool appears as its own service: `internal-assistant`, `support-desk`, `developer-tools`, `contract-review`, `m365-copilot`.
3. Check that nothing was lost. The two numbers should be equal:

   ```bash
   docker compose exec -T postgres psql -U conformance -d conformance -tAc "SELECT count(*) FROM requests"
   ```

   ```bash
   docker compose exec -T clickhouse clickhouse-client --password OPENLIT -d openlit -q "SELECT count() FROM otel_traces WHERE ResourceAttributes['service.namespace'] = 'conformance'"
   ```

4. An application instrumented with the OpenLIT SDK, calling through the gateway:

   ```bash
   pip install openlit openai && python examples/openlit_app.py
   ```

   In OpenLIT, filter by service `openlit-example-app`. The trace contains the application's own spans and, inside them, the gateway's span with the policy decision.

5. Resilience. Stop OpenLIT, send a request, start OpenLIT again:

   ```bash
   docker compose stop openlit && ./scripts/send-examples.sh >/dev/null; docker compose start openlit
   ```

   The requests still succeed. Settings shows "Endpoint unreachable, retrying" with a queue, and within about a minute after OpenLIT is back the queue is empty and the traces appear.

## 6. A real application

Any application that uses the OpenAI or Anthropic SDK needs only a different base URL and key. Create a key for it under **Tools** first.

Python, OpenAI SDK:

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="<gateway key>")
reply = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[{"role": "user", "content": "Hello"}],
    extra_headers={"X-End-User": "name@company.com"},
)
print(reply.choices[0].message.content)
```

Node.js, OpenAI SDK:

```js
import OpenAI from "openai";

const client = new OpenAI({ baseURL: "http://localhost:8000/v1", apiKey: "<gateway key>" });
const reply = await client.chat.completions.create(
  { model: "gpt-4o-mini", messages: [{ role: "user", content: "Hello" }] },
  { headers: { "X-End-User": "name@company.com" } },
);
console.log(reply.choices[0].message.content);
```

Python, Anthropic SDK:

```python
import anthropic

client = anthropic.Anthropic(base_url="http://localhost:8000", api_key="<gateway key>")
message = client.messages.create(model="claude-sonnet-4-5", max_tokens=300,
                                 messages=[{"role": "user", "content": "Hello"}],
                                 extra_headers={"X-End-User": "name@company.com"})
print(message.content[0].text)
```

LangChain:

```python
from langchain_openai import ChatOpenAI

llm = ChatOpenAI(base_url="http://localhost:8000/v1", api_key="<gateway key>", model="gpt-4o-mini",
                 default_headers={"X-End-User": "name@company.com"})
print(llm.invoke("Hello").content)
```

Claude Code, for one developer:

```bash
ANTHROPIC_BASE_URL=http://localhost:8000 ANTHROPIC_AUTH_TOKEN=<personal gateway key> claude
```

For each, check that the request appears in Activity under the right person and tool, and in OpenLIT under that tool's service. Then send a card number and confirm the provider receives `[CREDIT_CARD_1]`.

## 7. Real model providers

Put the provider in `.env` and restart the gateway with `docker compose up -d`.

| Provider | Settings |
|---|---|
| OpenAI | `OPENAI_BASE_URL=https://api.openai.com/v1`, `OPENAI_API_KEY=...` |
| Azure OpenAI | `OPENAI_BASE_URL=https://<resource>.openai.azure.com/openai/v1`, `OPENAI_API_KEY=...`, `OPENAI_AUTH_STYLE=api-key` |
| Anthropic | `ANTHROPIC_BASE_URL=https://api.anthropic.com`, `ANTHROPIC_API_KEY=...` |
| Groq (free tier) | `OPENAI_BASE_URL=https://api.groq.com/openai/v1`, `OPENAI_API_KEY=...` |
| Google Gemini (free tier) | `OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai`, `OPENAI_API_KEY=...` |
| Local models | `docker compose -f docker-compose.yml -f docker-compose.local-llm.yml up -d` (add `-f docker-compose.gpu.yml` on an NVIDIA GPU) |

Set `DEMO_APP_MODEL` to one of the provider's models so the sample tool at port 8090 uses it. The gateway lists the provider's models:

```bash
curl -s http://localhost:8000/v1/models -H "Authorization: Bearer gw_demo_internal_assistant_local_only"
```

Then run `MODEL=<model name> ./scripts/send-examples.sh`. Send only test data to a free tier. Answers are now real model text. The card and IBAN must still arrive at the model as placeholders, and the key must still be blocked before it leaves.

## 8. Notifications

1. Set one channel in `.env`, for example `SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...`, and restart the gateway.
2. In Settings, click **Send test**. The message arrives in the channel, and Settings lists it as Delivered.
3. Send the cloud key example. A "Credential shared with an AI tool" alert arrives within seconds. It names the person and the tool, never the key.

Without a channel configured, the demo sends notifications to the simulator. To see them:

```bash
curl -s http://localhost:9000/hooks/alerts | head -c 600
```

## 9. AI inventory, review portal and requester link

The review teams (Security, Privacy, Legal, Architecture by default) do not need console accounts. Each member gets a personal link to the review portal. Requesters get a private link to follow their request.

**Set up reviewers**

1. In the console, open **AI inventory**, then **Reviewers**.
2. Add one person per team with their name, email and team. Each gets a link. With SMTP configured it is emailed to them; otherwise copy it and send it.

**Request and review**

1. Open http://localhost:8080/request in a private window. Submit a request with "Personal data" ticked.
2. The confirmation shows **Your private link**. Click **Open my request page**: all four teams show Pending.
3. Open the Privacy reviewer's link in another private window. The request is under **Waiting**. Open it, choose **Request changes**, write a note, keep **Show this note to the requester** ticked, and save.
4. In the console, the inventory shows Privacy as Changes requested, decided by that reviewer, within 20 seconds and without reloading. The admin log records the decision as made through the review portal.
5. On the requester page (it refreshes every minute, or reload it), the status is **Changes requested** with Privacy's note. Write a reply and send it.
6. In the portal and in the console, the reply appears in the discussion marked **Requester**.
7. Open the Security reviewer's link, approve with a note and untick **Show this note to the requester**. The requester sees "Approved" for Security, but not the note.
8. Add a comment in the portal without **Also show it to the requester**: the requester does not see it. Tick it on a second comment: they do.
9. Approve with all four teams. The overall decision becomes Approved, for the console, the portal and the requester.

**Links**

- In the console, open a use case and click **Requester link** to get the requester's link again.
- Under **Reviewers**, **New link** replaces a reviewer's link (the old one shows "This review link is not valid any more") and **Revoke** removes access.
- The older status check still works: **Check status** on the request page with the reference and email shows each team's status.

**Unapproved use**

Register a new tool under Tools, call it with its key, and look at "AI in use without approval" in the inventory. The tool is listed until a use case linked to it is approved.

## 10. Audit integrity

Change a stored record on purpose and verify:

```bash
docker compose exec -T postgres psql -U conformance -d conformance -c "UPDATE requests SET action='allowed' WHERE id=(SELECT id FROM requests WHERE action='blocked' ORDER BY ts DESC LIMIT 1) RETURNING id;"
```

```bash
docker compose exec gateway python -m app.cli verify-ledger
```

Expected: `"valid": false` with that record's ID. Restore it, replacing `THE_ID` with the ID printed above, and verify again; it should report `"valid": true`:

```bash
docker compose exec -T postgres psql -U conformance -d conformance -c "UPDATE requests SET action='blocked' WHERE id='THE_ID';"
```

## 11. Performance

```bash
pip install httpx && python scripts/loadtest.py --requests 500 --concurrency 20
```

The script prints throughput, latency percentiles and outcomes. Against the simulator this measures the gateway itself. As a reference, a 4-vCPU test machine running the whole stack (gateway, both databases, OpenLIT and the simulator) handled about 86 requests per second at 30 concurrent requests. The gateway's own overhead per request is on the Overview page under Coverage, typically a few milliseconds. With a real provider, the provider's response time dominates.

## 12. Before real users

- [ ] `DEMO_MODE=false`, `DEMO_SEED=false`, connectors `disabled` or `live`, started from empty volumes
- [ ] Strong `ADMIN_PASSWORD`, `SECRET_KEY` and `POSTGRES_PASSWORD`. The gateway refuses the default admin password outside demo mode
- [ ] OpenLIT: change the password of `user@openlit.io` in OpenLIT's settings or configure Microsoft or Okta sign-in, and change `OPENLIT_DB_PASSWORD`, `NATS_RECEIVER_PASSWORD`, `NATS_ENGINE_PASSWORD`
- [ ] TLS in front of the console (8080), the gateway (8000) and OpenLIT (3000). `BIND_ADDRESS=127.0.0.1` when the reverse proxy runs on the same host
- [ ] `DASHBOARD_URL`, `GATEWAY_PUBLIC_URL`, `OPENLIT_URL` set to the real addresses
- [ ] Prompt storage and retention agreed with your privacy officer (`STORE_PROMPTS`, `RETENTION_DAYS`, `OTEL_EXPORT_CONTENT`, `OTEL_EXPORT_USER`)
- [ ] A notification channel tested with **Send test**
- [ ] Backups of the `pgdata` and `gateway-data` volumes scheduled. `clickhouse-data` holds OpenLIT's traces
- [ ] `python -m app.cli verify-ledger` scheduled and alerting on failure
- [ ] The pilot tool tested end to end as in section 6, in Monitor mode first

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `gateway` not healthy | `docker compose logs gateway`. On the first start it is loading demo data |
| `openlit` not healthy | `docker compose logs openlit clickhouse`. ClickHouse needs memory; plan 1.5 GB for the OpenLIT services |
| Settings shows "Endpoint unreachable, retrying" | OpenLIT is down or still starting. Traces are queued and delivered when it is back |
| "Open trace" goes to the wrong address | Set `OPENLIT_URL` to the address you use in the browser |
| OpenLIT login loops back to the login page | `OPENLIT_URL` must match the address in the browser, including the port |
| 401 Unknown gateway key | Wrong or revoked key. Create one under Tools |
| 403 policy_violation | The policy blocked the request. The message says why |
| 502 | The provider cannot be reached. Check the base URL, the key and outbound firewall rules |
| Requests show as "Unattributed" | The tool does not send `X-End-User`, or it is not marked as trusted |
| Port already in use | Change `GATEWAY_PORT`, `DASHBOARD_PORT`, `OPENLIT_PORT`, `DEMO_APP_PORT` or `SIMULATOR_PORT` in `.env` |
