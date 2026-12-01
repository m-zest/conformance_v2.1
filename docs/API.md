# API reference

Conformance exposes three groups of endpoints on the gateway (port 8000):

| Group | Path | Who calls it | Authentication |
|---|---|---|---|
| Gateway | `/v1/...` | AI tools | Gateway key or OIDC token |
| Public | `/api/intake/...`, `/.well-known/jwks.json`, `/healthz`, `/readyz` | Employees, verifiers, monitoring | None, or a personal link token |
| Review portal | `/api/review/...` | Review team members without a console account | Personal link token |
| Console | `/api/...` | The dashboard and scripts | Session cookie from `/api/auth/login` |

The interactive OpenAPI description is at `http://<gateway>:8000/api/docs`, and the raw schema is at `/api/openapi.json`.

The dashboard container proxies `/api/` to the gateway, so console and public calls also work through port 8080.

## Gateway

These endpoints follow the provider APIs exactly, so official SDKs work unchanged. Point the SDK's base URL at the gateway and use a gateway key.

| Method and path | Protocol | Forwarded to |
|---|---|---|
| `POST /v1/chat/completions` | OpenAI chat completions, streaming supported | `OPENAI_BASE_URL` |
| `POST /v1/responses` | OpenAI responses, streaming supported | `OPENAI_BASE_URL` |
| `POST /v1/messages` | Anthropic messages, streaming supported | `ANTHROPIC_BASE_URL` |
| `POST /v1/messages/count_tokens` | Anthropic token count, passed through | `ANTHROPIC_BASE_URL` |
| `GET /v1/models` | Model list, passed through | Either upstream |

### Request headers

| Header | Required | Meaning |
|---|---|---|
| `Authorization: Bearer <key>`, or `x-api-key: <key>`, or `api-key: <key>` | Yes | Gateway key or OIDC token |
| `X-End-User` | For application keys | The signed-in employee, usually an email address. Ignored unless the tool is trusted |
| `X-End-User-Name`, `X-End-User-Team` | No | Display name and team, used in the dashboard |
| `X-Gateway-App` | With OIDC tokens | Which registered tool the request belongs to |
| `traceparent` | No | W3C trace context. The gateway span joins this trace in OpenLIT |

### Response headers

| Header | Meaning |
|---|---|
| `x-conformance-request-id` | Interaction ID, as shown in Activity |
| `x-conformance-action` | `allowed`, `masked` or `blocked` |
| `x-conformance-findings` | Sensitive items found in the whole request |
| `x-conformance-findings-latest` | Items found in the latest message only (chat clients resend the history) |
| `x-conformance-masked-latest` | Items masked in the latest message |
| `x-conformance-policy-mode` | `monitor` or `enforce` |
| `x-conformance-trace-id` | OpenTelemetry trace ID, when trace export is on |
| `x-conformance-route-mode`, `-tier`, `-reason` | Only when the policy routes ([ROUTING.md](ROUTING.md)): `shadow` or `enforce`, the tier chosen (`light`, `medium`, `heavy`, `local`, or `pinned`) and why |

### Errors

| Status | Body `error.type` | Meaning |
|---|---|---|
| 400 | `invalid_request_error` | The body is not a JSON object |
| 401 | `authentication_error` | Missing, unknown, revoked or expired key |
| 403 | `policy_violation` (OpenAI) or `permission_error` (Anthropic) | Blocked by policy. The message names what to remove and gives a reference |
| 413 | `invalid_request_error` | Body larger than `MAX_BODY_BYTES` |
| 502 | `api_error` | The model provider could not be reached |

Errors from the provider itself, such as an unknown model, are passed through with the provider's status code and body.

### Example

```bash
curl http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer gw_demo_internal_assistant_local_only" \
  -H "X-End-User: elena.marchetti@meridian.example" \
  -H "Content-Type: application/json" \
  -d '{"model": "simulator-small", "messages": [{"role": "user", "content": "Hello"}]}'
```

## Compliance token

Every forwarded request carries `X-Compliance-Token`, an ES256 JWT. The public key is at `GET /.well-known/jwks.json`.

| Claim | Meaning |
|---|---|
| `iss`, `aud` | `SIGNING_ISSUER`, `SIGNING_AUDIENCE` |
| `iat`, `nbf`, `exp` | Validity window, `SIGNING_TTL_SECONDS` (default 120) |
| `jti` | Interaction ID |
| `sub`, `app` | Internal user ID, tool identifier |
| `pol` | `{id, ver, mode}` of the policy that decided |
| `dec` | `allowed` or `masked` |
| `bh` | Base64url SHA-256 of the exact body forwarded |
| `route` | Only when the policy routes: `{mode, tier, alias, reason}`. In enforce mode `bh` covers the routed body |

`sdk/conformance_verifier.py` verifies it in a few lines.

## Public endpoints

| Method and path | Purpose |
|---|---|
| `GET /healthz` | Process is up |
| `GET /readyz` | Database is reachable (503 if not) |
| `GET /.well-known/jwks.json` | Public signing key |
| `GET /api/intake/config` | Review teams and data categories for the request form |
| `POST /api/intake` | Submit an AI tool request. Rate limited per address (`INTAKE_MAX_PER_HOUR`) |
| `GET /api/intake/status?ref=AI-0012&email=...` | Review status of a request. Needs both values |
| `GET /api/intake/track` | Everything the requester may see: what they submitted, each team's status, the notes and comments shared with them. Needs the requester token |
| `POST /api/intake/track/reply` `{text}` | The requester replies to the teams. Needs the requester token |

`INTAKE_ENABLED=false` turns the intake endpoints off.

### Personal links

Requesters and reviewers have no console account. They use a personal link such as `https://console.example.com/request/track#q.<id>.<signature>` or `https://console.example.com/review#r.<id>.<signature>`. The part after `#` is the token: the browser never sends it to the server as part of the address, so it does not appear in access logs. The page sends it as `Authorization: Bearer <token>`.

The signature is an HMAC with the installation secret (`SECRET_KEY`). Nothing secret is stored in the database. A reviewer link stops working when the reviewer is revoked or given a new link. A requester link is valid for the life of the request. Changing `SECRET_KEY` invalidates every link.

## Review portal

For members of the review teams. The token identifies the reviewer and their team.

| Method and path | Purpose |
|---|---|
| `GET /api/review/me` | Name, email, team |
| `GET /api/review/cases` | All requests with this team's status, newest first, and counts |
| `GET /api/review/cases/{id}` | One request: details, every team's decision and note, discussion, live usage |
| `POST /api/review/cases/{id}/decision` `{status, note, share_note}` | Record this team's decision. A note is required for `changes_requested` and `rejected` |
| `POST /api/review/cases/{id}/comments` `{text, share}` | Comment. `share: true` shows it to the requester |

`share_note` defaults to sharing the note only when the requester has to act (changes requested, rejected).

## Console API

Sign in first. The session cookie is HttpOnly and lasts `SESSION_HOURS`.

```bash
curl -c cookies.txt -H "Content-Type: application/json" http://localhost:8000/api/auth/login \
  -d '{"email": "admin@meridian.example", "password": "ChangeMe-Pilot-2026"}'

curl -b cookies.txt "http://localhost:8000/api/overview?range=7d"
```

Roles: **admin** can do everything, **analyst** can triage and edit the inventory, **auditor** can only read.

### Monitoring

| Method and path | Role | Purpose |
|---|---|---|
| `GET /api/overview?range=24h\|7d\|14d\|30d` | any | Figures, series, categories, top people, teams, tools, coverage |
| `GET /api/activity?range&user_id&app_id&action&category&source&severity&flagged&q&cursor&limit` | any | Interactions, newest first, cursor paginated |
| `GET /api/activity/{id}` | any | One interaction with findings, redacted text, ledger entry and trace link |
| `GET /api/alerts?status=open\|acknowledged\|resolved\|false_positive\|active\|all&severity&source&user_id` | any | Alert inbox and counts |
| `GET /api/alerts/{id}` | any | Alert with its latest interaction and history |
| `POST /api/alerts/{id}` `{status, assignee, note}` | analyst | Triage |
| `GET /api/users?range&q&team` | any | People ranked by risk |
| `GET /api/users/{id}?range` | any | Person profile |
| `POST /api/users/import` `[{email, name, team, title, github_login}]` | admin | Load directory attributes |
| `GET /api/meta` | any | Tools, categories, severities for filters |

### Tools, keys and policies

| Method and path | Role | Purpose |
|---|---|---|
| `GET /api/apps?range` | any | Tools with usage and projections |
| `POST /api/apps` `{name, slug, owner, policy_id, trust_end_user}` | admin | Register a tool |
| `PATCH /api/apps/{id}` | admin | Change policy, trust, enabled |
| `GET /api/apps/{id}/keys` | admin | Keys (prefix only) |
| `POST /api/apps/{id}/keys` `{name, user_email, expires_days}` | admin | Create a key. The full key is returned once |
| `DELETE /api/keys/{id}` | admin | Revoke |
| `GET /api/policies` | any | Policies and categories |
| `POST /api/policies`, `PUT /api/policies/{id}` | admin | Create or change (versioned). With routing enabled, an optional `routing` block ([ROUTING.md](ROUTING.md)): left out keeps the stored block, `null` removes it |
| `GET /api/routing/status` | any | Only with routing enabled: tiers, models and prices from the LiteLLM configuration |
| `POST /api/policies/test` `{text, policy_id}` | any | Dry run. Nothing is stored |

### AI inventory

| Method and path | Role | Purpose |
|---|---|---|
| `GET /api/inventory?q&stage&decision_filter&risk` | any | Use cases, summary, review queue, tools in use without approval |
| `GET /api/inventory/meta` | any | Teams, stages, risk classes, categories |
| `POST /api/inventory` | analyst | Register a use case |
| `GET /api/inventory/{id}` | any | Use case with reviews, usage and history |
| `PATCH /api/inventory/{id}` | analyst | Change fields (recorded in the history) |
| `POST /api/inventory/{id}/reviews/{team}` `{status, note, share_note}` | analyst | Record a team decision. A note is required for changes requested and rejected |
| `POST /api/inventory/{id}/comments` `{text, team, share}` | analyst | Comment. `share: true` shows it to the requester |
| `GET /api/inventory/{id}/requester-link` | analyst | The requester's private link |
| `GET /api/reviewers` | analyst | Reviewers and their links |
| `POST /api/reviewers` `{name, email, team}` | analyst | Add a reviewer. The link is emailed when SMTP is configured |
| `POST /api/reviewers/{id}/new-link` | analyst | Issue a new link. The old one stops working |
| `DELETE /api/reviewers/{id}` | analyst | Revoke |
| `GET /api/inventory/export` | any | CSV register |

### Copilot

| Method and path | Role | Purpose |
|---|---|---|
| `GET /api/copilot?range` | any | Microsoft 365 and GitHub Copilot views |
| `GET /api/connectors` | any | Connector status |
| `POST /api/connectors/{id}/sync` | admin | Run a connector now |

### Audit and system

| Method and path | Role | Purpose |
|---|---|---|
| `GET /api/audit/ledger?limit` | any | Latest ledger entries |
| `GET /api/audit/verify` | any | Recompute and verify the whole chain |
| `GET /api/audit/admin-log?limit` | any | Administrative actions |
| `GET /api/audit/export?start&end&format=csv\|json` | any | Interaction records with ledger hashes (no prompt text). At most one year |
| `GET /api/settings/system` | any | Detectors, observability, privacy, signing, notifications, demo state |
| `GET /api/alert-rules`, `PATCH /api/alert-rules/{id}` | any, admin | Alert rules |
| `POST /api/settings/notifications/test` | admin | Send a test notification |
| `GET /api/admins`, `POST /api/admins`, `PATCH /api/admins/{id}` | admin | Console accounts |
| `GET /api/auth/me`, `POST /api/auth/logout`, `POST /api/auth/password` | any | Session and password |
