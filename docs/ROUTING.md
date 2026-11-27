# Routing (design)

Status: **phases 1 and 2 done.** The design was reviewed and approved with the changes recorded in section 12. Phase 2 put LiteLLM in the stack, added the routing block to policies, the route columns to records and the hook in the proxy. The router decides by its hard rules only: until the classifier of phase 4 is installed, every request that no hard rule decides goes to the large tier with reason `fallback`. No evaluation has been run yet, so this document contains no measured results.

Conformance Router sends each AI coding request to the smallest model that can solve it, through a LiteLLM gateway, and measures that the quality stays close to always using the largest model while tokens, cost and latency drop. It is built for Topic 1 of the OTP Bank IT Hackathon 2026 and as an optional feature of Conformance.

## 1. Goals and how they are scored

Every part of this design serves one of the jury criteria, in this order:

| # | Criterion | What serves it |
|---|---|---|
| 1 | Routing accuracy (accuracy, F1, ROC-AUC against ground truth) | Ground-truth labels from real test runs (section 8.2), a calibrated classifier (5.2), evaluation on a held-out test split |
| 2 | Reproducibility | Cached raw responses keyed by model and prompt, fixed seeds and splits, versioned model artifact with a config hash, `make eval` re-runs from the cache with identical decisions |
| 3 | Solution quality (pass rate on unit tests) | The threshold τ (5.3) and the cascade that verifies and escalates (6) |
| 4 | Resource efficiency (tokens, cost, latency, compute) | Cheapest tier that is likely to pass, under 10 ms routing overhead, local tier for sensitive requests |
| 5 | Comparison against always-large | `always-large` is a first-class strategy in every report, with "% of quality retained" and "% of cost saved" |
| 6 | Technical quality and innovation | Isolated package, off by default, LiteLLM as an optional override, data residency rule, audit trail of every routing decision |

Anything that serves none of these is out of scope.

## 2. Constraints

These come first, because the branch must merge into `main` without changing anything for existing users.

- **Off by default.** `ROUTING_ENABLED=false` unless the routing override is used. When it is off, the routing package is not imported and the request path is byte-for-byte what it is today: same upstream, same body, same signed token.
- **Opt-in per policy.** Even with routing enabled, a policy routes only when its routing mode is `shadow` or `enforce`. The default mode is `off`.
- **Isolated code.** Everything lives in `backend/app/routing/`. The existing code gets one hook in `proxy.py`, an optional `routing` block on the policy, new nullable columns on the request record, and new console pages behind a feature flag.
- **Optional infrastructure.** LiteLLM, the test sandbox and the evaluation runner are added by `docker-compose.routing.yml`, not by the base `docker-compose.yml`. Their Python dependencies are installed only when the gateway is built with `INSTALL_ROUTING=true`.
- **No hard-coded model names.** Tier to model mapping lives in the LiteLLM configuration and the policy.
- **Honest numbers.** Every number in the documentation, the console and the README comes from a run stored in `eval/reports/`. Runs against the simulator are labelled as such and are never presented as measurements.

## 3. Architecture

```mermaid
flowchart LR
    T["AI tool<br/>Claude Code, chatbot"] --> GW

    subgraph GW["Conformance gateway"]
        direction TB
        D["Identify, detect, policy,<br/>mask or block (existing)"]
        R["Router<br/>hard rules, features,<br/>classifier, decision"]
        S["Sign token over<br/>the routed body (existing)"]
        C["Cascade<br/>verify and escalate"]
        D --> R --> S --> C
    end

    C -- "tier alias" --> L["LiteLLM proxy<br/>tier-small · tier-medium<br/>tier-large · tier-local"]
    C -- "code + tests" --> SB["Sandbox<br/>no network, read-only,<br/>CPU, memory, time limits"]
    L --> P1["Small model"]
    L --> P2["Medium model"]
    L --> P3["Large model"]
    L --> P4["Local model<br/>Ollama, on-prem"]
    GW --> REC["Record, ledger,<br/>trace with route.*"]

    subgraph EV["Evaluation (offline)"]
        direction TB
        DS["Datasets<br/>HumanEval+, MBPP+,<br/>LiveCodeBench, tickets"] --> LB["Labelling<br/>every tier, k=3, cached"]
        LB --> TR["Train, calibrate,<br/>version the model"]
        LB --> RP["Strategies and reports<br/>results.json, charts"]
    end

    TR -. "model artifact" .-> R
    LB --> L
    LB --> SB
    RP -. "results.json" .-> UI["Console: Routing pages"]
```

### 3.1 Where routing sits in the request path

In `Gateway.handle()` the order becomes:

```text
identify → parse → resolve user → policy → scan → apply_policy
→ block (return 403)                                  existing, unchanged
→ mask                                                existing, unchanged
→ route = router.plan(...)                            NEW, only when routing is on for this policy
→ if route.enforced: body["model"] = alias; payload = serialize(body); upstream = LiteLLM
→ sign token over payload                             existing, now covers the routed body
→ forward, or forward with cascade                    cascade only when enabled and tests were supplied
```

Blocked requests are never routed. Masked requests are routed on the masked body, so the router never sees a value the policy removed.

### 3.2 Modes

| Mode | Forwarded to | Body | Recorded |
|---|---|---|---|
| `off` (default) | The configured provider, as today | Unchanged | Nothing new |
| `shadow` | The configured provider, as today | Unchanged | The decision the router would have made, and its estimated cost |
| `enforce` | LiteLLM | `model` set to the tier alias | The decision, the actual cost, the always-large baseline cost and the saving |

This mirrors the existing monitor and enforce modes, and the console uses the same pattern.

## 4. Components

| Module | Responsibility | Phase |
|---|---|---|
| `routing/tiers.py` | Loads the tier list (`tier-small`, `tier-medium`, `tier-large`, `tier-local`) and their prices from the LiteLLM configuration, the single source of truth. Cost for a tier | 2, done |
| `routing/policy.py` | The policy's routing block: parsing, defaults, validation against the tiers | 2, done |
| `routing/router.py` | `plan()`: hard rules, then the classifier and the decision rule; returns a `RouteDecision` with tier, alias, reason, p_success, τ, and the route columns, headers and token claim | 2, done (hard rules and fallback) |
| `routing/telemetry.py` | `conformance.route.*` attributes for the existing span | 2, done |
| `routing/api.py` | Console endpoints. Now: `GET /api/routing/status` | 2, started |
| `routing/features.py` | Cheap features of a request (5.1). Pure Python plus an optional cached embedding. Budget: under 5 ms | 4 |
| `routing/classifier.py` | Loads a versioned model artifact and returns calibrated P(success) per tier. No pickle at runtime (5.2) | 4 |
| `routing/models/` | Versioned classifier artifacts (`router-<version>.json`) with the training config hash | 4 |
| `routing/cascade.py` | Verify and escalate for non-streaming requests with tests (6). Calls the sandbox, never executes code itself | 5 |
| `sandbox/` (service) | Runs code against tests in an isolated container (6.2) | 5 |
| `eval/` | Datasets, labelling, training, strategies, metrics, reports (8) | 3 |

### 4.1 Policy routing block

A new nullable JSON column `routing` on `policies`. Missing or `null` means off.

```json
{
  "mode": "off | shadow | enforce",
  "tau": 0.85,
  "allow_pinning": false,
  "pinnable_models": [],
  "data_residency": true,
  "residency_categories": ["secret.credential", "pii.financial", "pii.identity", "pii.health", "confidential"],
  "cascade": false,
  "max_escalations": 2,
  "monthly_budget_usd": null,
  "tiers": {"small": "tier-small", "medium": "tier-medium", "large": "tier-large", "local": "tier-local"}
}
```

Policies are shared by tools, so a tool gets routing by using a policy with routing on. The console's Routing policy page lists each policy with the tools that use it.

The block is set with `PUT /api/policies/{id}` (field `routing`). It is validated against the tiers LiteLLM serves: every alias must be a group of the right tier, pinnable models must be LiteLLM groups, and data residency needs a local tier. An update that leaves the field out keeps the stored block; `null` removes it. Every change is in the admin log with the old and new block. A gateway started without routing refuses a routing block and does not show the field.

### 4.2 Configuration

Gateway settings, set by `docker-compose.routing.yml`:

| Setting | Default | Meaning |
|---|---|---|
| `ROUTING_ENABLED` | `false` | Master switch. Off means the routing package is not loaded |
| `ROUTING_UPSTREAM_URL` | `http://litellm:4000` | LiteLLM proxy, used only for enforced routes |
| `ROUTING_UPSTREAM_KEY` | `LITELLM_MASTER_KEY` | The gateway's key for LiteLLM |
| `ROUTING_TIERS_FILE` | `/etc/conformance/litellm.yaml` | The LiteLLM configuration, mounted read-only, read for tiers and prices |
| `ROUTING_MODEL` | `routing/models/router-latest.json` | Classifier artifact (phase 4) |
| `ROUTING_EMBEDDINGS` | `true` | Use the sentence embedding feature (phase 4) |
| `SANDBOX_URL` | `http://sandbox:8080` | Test sandbox for the cascade (phase 5) |

Compose variables, in `.env` (`scripts/setup-routing.sh` writes them):

| Variable | Default | Meaning |
|---|---|---|
| `ROUTING_TIERS_CONFIG` | `config.simulator.yaml` | LiteLLM configuration in `deploy/litellm/`: the simulator tiers or `config.yaml` with the real models |
| `ROUTING_GROQ_API_KEY` | empty | Small and medium tiers, and the gpt-oss-120b comparison. Only the `litellm` container gets it |
| `ROUTING_LARGE_API_KEY` | empty | Large tier. Only the `litellm` container gets it |
| `LITELLM_MASTER_KEY` | a local-only value | Random value written by the setup script |
| `ROUTING_LOCAL_MODEL` | `qwen2.5-coder:1.5b` | Model pulled into Ollama for the residency tier (profile `local-tier`) |

The gateway never sees the provider keys: it holds only the LiteLLM key.

### 4.3 LiteLLM

LiteLLM 1.109.1 (released 12 November 2026, MIT licence), installed from PyPI into `deploy/litellm/Dockerfile`: non-root, read-only root file system, all capabilities dropped, a health check on `/health/liveliness`, the admin UI and the remote price map switched off. It has no published port: only the gateway reaches it, on the compose network.

`deploy/litellm/config.yaml` defines one model group per tier. These are the tiers agreed in the design review:

| Group | Tier | Model | Role |
|---|---|---|---|
| `tier-small` | small | `groq/llama-3.1-8b-instant` | Quality step |
| `tier-medium` | medium | `groq/openai/gpt-oss-20b` | Quality step |
| `tier-large` | large | `anthropic/claude-sonnet-5-5` through Anthropic's API. An OpenAI model can take its place (commented block in the file) | Quality step and the baseline |
| `tier-local` | local | `ollama_chat/qwen2.5-coder:1.5b` in Ollama on the server | **Residency tier, not a quality tier.** Chosen only by the data residency rule, never as a size step, no cloud fallback |
| `compare-gpt-oss-120b` | none | `groq/openai/gpt-oss-120b` | Evaluation only: an extra comparison strategy, not a tier |

Availability fallbacks (rate limits, outages) are `tier-small → tier-medium → tier-large`. The cascade handles quality. A request that LiteLLM moved to another group is recorded with the tier that actually answered (`route_answered_tier`, from LiteLLM's `x-litellm-model-group` response header) and priced at that tier. The evaluation calls each tier with fallbacks disabled, so a label always names the model that answered.

`deploy/litellm/config.simulator.yaml` maps the four tiers and the comparison group to a second simulator (`tier-simulator`), so the stack runs without any API key. It uses the same prices as `config.yaml`.

**Prices.** USD per million tokens, from `model_info` in `config.yaml`. The gateway, LiteLLM and the evaluation all read them from that file.

| Model | Input | Output | Source | Confirmed on the provider's page |
|---|---|---|---|---|
| Claude Sonnet 5.5 | 2.00 | 10.00 | Anthropic pricing page (cache read 0.10, 5-minute cache write 2.50) | Yes |
| gpt-oss-20b on Groq | 0.075 | 0.30 | LiteLLM 1.109.1 price table | **No** |
| gpt-oss-120b on Groq | 0.15 | 0.60 | LiteLLM 1.109.1 price table | **No** |
| llama-3.1-8b-instant on Groq | 0.05 | 0.08 | Published third-party lists; not in the LiteLLM table | **No** |
| qwen2.5-coder:1.5b, local | 0 | 0 | Runs on the server; compute time is reported separately | Not applicable |

The Groq pages (`groq.com`, `console.groq.com`) and `openai.com` are not reachable from the development environment, so the Groq prices could not be checked there. They are marked `conformance_price_confirmed: false` in the file, and the evaluation reports show that flag next to every cost. They are to be checked on Groq's pricing page before the labelling run, and the flag set to true.

**Reasoning and thinking tokens.** Groq reports the reasoning tokens of the gpt-oss models inside `completion_tokens`, and Anthropic reports thinking tokens inside `output_tokens`, so both are billed at the output price in every cost figure. The evaluation also stores the reasoning token count separately.

**Claude Sonnet 5.5 sampling.** The model accepts only its default temperature, top_p and top_k and returns HTTP 400 for others. The large tier drops these parameters (`additional_drop_params`), so the large tier always answers at its default sampling.

**Protocols.** Verified with the simulator tiers: LiteLLM serves `/v1/chat/completions`, `/v1/responses` and `/v1/messages` (Anthropic format, used by Claude Code) for every group, streaming and non-streaming. LiteLLM answers with the group name as `model`; the gateway records the model that answered from the `x-litellm-model-name` header and removes LiteLLM's own `x-litellm-*` headers (they name internal hosts and spend) from the response to the client.

**Compliance token.** In enforce mode the token is signed over the routed body that the gateway sends to LiteLLM and carries a `route` claim. LiteLLM authenticates the gateway with its key; it changes the body again before calling the provider, so providers behind it cannot check `bh`. The tier simulator therefore runs with `REQUIRE_COMPLIANCE_TOKEN=false` and is reachable only inside the compose network. The main simulator still requires the token for every request that is not routed.

## 5. The router

### 5.1 Features

Computed from the latest user turn plus the code context, after masking:

| Group | Features |
|---|---|
| Size | Prompt tokens (estimated), code blocks, lines of code, files or paths mentioned |
| Task type | Counts of easy markers (rename, typo, label, docstring, comment, format) and hard markers (refactor, concurrency, async, race, deadlock, migration, security, algorithm, performance, optimise) |
| Signals | Programming language, stack trace present, failing test output quoted, "write tests" requested |
| Embedding | 384-dimension sentence embedding of the latest user turn (`bge-small-en-v1.5` via ONNX Runtime on CPU, no PyTorch), cached by text hash |

The embedding is the only costly feature. It is measured separately, and the evaluation reports the classifier with and without it, so its value is shown rather than assumed.

### 5.2 Classifier

- One calibrated probability per tier: P(small suffices), P(medium suffices). P(large) is the reference: the large model is the baseline that must be matched.
- Probabilities are made monotone: P(small) ≤ P(medium) ≤ 1.
- Models compared in the evaluation: logistic regression and gradient boosting (LightGBM), each with and without the embedding, calibrated with isotonic regression or Platt scaling on the validation split.
- The model shipped to the gateway is stored as a JSON artifact (weights, scaler, calibration table, feature list, training config hash, dataset hashes). Inference is a few NumPy operations. No pickle is loaded at runtime. If gradient boosting wins clearly, it is exported to a non-pickle format before it is shipped.
- If the artifact is missing or invalid, the router does not guess: it routes to `tier-large` with reason `fallback` and logs it once.

### 5.3 Decision rule

Choose the cheapest tier whose calibrated P(success) is at least τ:

```text
tier = small   if P(small)  ≥ τ
       medium  if P(medium) ≥ τ
       large   otherwise
```

τ is set per policy: it is the quality versus cost control. The console shows the effect of a τ value on the test split, from `results.json`, before it is saved.

### 5.4 Hard rules, applied before the classifier

| Order | Rule | Effect | Recorded reason | Phase |
|---|---|---|---|---|
| 1 | **Data residency.** Detection found a finding in `residency_categories` (default: credentials and secrets, financial identifiers such as card numbers and IBANs, national IDs, health information, confidential business data) | Forced to `tier-local` (on-prem). Never escalated to a cloud tier | `data_residency` | 2, done |
| 2 | **Pinning.** `allow_pinning` is on and the client asked for a tier alias (`tier-small`) or a group in `pinnable_models` | Forwarded to that group through LiteLLM | `pinned` | 2, done |
| 3 | **Budget.** The tool has used its monthly budget | One tier lower than the classifier's choice, and a budget alert through the existing alert engine | `budget` | 4 |
| 4 | Classifier and decision rule | Section 5.3 | `classifier` | 4 |
| 5 | No classifier installed | `tier-large` | `fallback` | 2, done |

Residency runs on the masked body and on the findings of the request, so it applies whether the policy logs or masks the data. If a policy needs residency but LiteLLM has no local group, the request is not routed (forwarded as without routing) and the error is logged; saving such a policy is refused.

Credentials are normally blocked by the Standard policy before routing. The residency rule matters for policies that log or mask them, and for sensitive data that is masked but whose context should still stay on-prem.

## 6. Cascade (verify and escalate)

### 6.1 Flow

Optional per policy, only for non-streaming requests that carry tests:

1. The caller sends tests in `X-Conformance-Tests` (base64 JSON: language, test code), or the evaluation harness supplies them.
2. The routed tier answers. The gateway extracts the code from the answer.
3. The sandbox runs the tests against the code.
4. If they fail, the request is sent again one tier up, with a new token. At most `max_escalations` (default 2) times.
5. The answer returned is the first that passes, or the last one with the test result in `x-conformance-route-tests`.

Every attempt is recorded: tier, tokens, cost, test result. Streaming requests are routed but never cascaded, because the answer is already on its way to the user. Residency-forced requests are not escalated to cloud tiers.

### 6.2 Sandbox

A separate container, never the gateway process:

- On an internal Docker network with no route to the internet. Only the gateway and the evaluation runner reach it.
- Read-only root file system, a small `tmpfs` work directory, non-root user, all capabilities dropped, `no-new-privileges`.
- Limits per run: CPU time, wall time, memory, number of processes, file size.
- Python only in the first version (HumanEval+, MBPP+, LiveCodeBench and the tickets are Python).

## 7. Records, ledger and telemetry

New nullable columns on the request record: `route_mode`, `route_tier`, `route_alias`, `route_reason`, `route_p_success`, `route_tau`, `route_escalations`, `route_requested_model`, `route_answered_tier`, `route_cost_usd`, `route_baseline_cost_usd`, `route_saved_usd`, `route_ms`, and `routing` on policies. They are added by the existing additive migration; a database created by the current `main` gets them on the first start and its ledger still verifies (checked in phase 2).

For an enforced route, the record's `model` is the model that answered and `cost_usd` is priced from the tier that answered. A shadow route keeps today's `model` and `cost_usd`; its `route_cost_usd` is the estimate for the chosen tier on the same token counts.

**Response headers** for a routed request: `x-conformance-route-mode`, `x-conformance-route-tier` (`pinned` for a pinned group outside the tiers), `x-conformance-route-reason`, and `x-conformance-route-p-success` once the classifier exists.

**Ledger.** The route fields are added to a record's ledger payload only when the record was routed. Records without routing produce exactly today's payload, so every existing ledger entry still verifies.

**Trace attributes**, added to the existing span: `conformance.route.mode`, `conformance.route.tier`, `conformance.route.alias`, `conformance.route.reason`, `conformance.route.tau`, `conformance.route.escalations`, `conformance.route.ms`, and when known `conformance.route.requested_model`, `conformance.route.answered_tier`, `conformance.route.p_success`, `conformance.route.cost_usd`, `conformance.route.baseline_cost_usd`, `conformance.route.saved_usd`.

**Baseline cost** is what the same token counts would have cost on `tier-large`, from the tier prices in the LiteLLM configuration. Saved = baseline minus actual (zero or negative in shadow mode, which only estimates).

## 8. Evaluation

The full procedure goes in `docs/EVALUATION.md` in phase 3. In short:

### 8.1 Data

| Set | Tasks | Purpose |
|---|---|---|
| HumanEval+ and MBPP+ (EvalPlus, pinned dataset versions with checksums) | about 540 | Primary, strong tests, cheap, reproducible |
| LiveCodeBench subset, problems released after the models' cutoff dates | to be chosen | Shows the router generalises and does not rely on memorised tasks |
| OTP-style tickets in `eval/datasets/tickets/` | 40 to 60 | Realistic work: label changes, validation, null pointer fixes, SQL migrations, REST endpoints, race conditions. Each with unit tests |

Train, validation and test splits use a fixed seed and are stratified by source. The test split is never used for training or calibration.

### 8.2 Ground truth

Every tier answers every task, k=3 samples, at temperature 0 where the model accepts it (Claude Sonnet 5.5 answers at its default sampling, see 4.3). Label = the cheapest quality tier that passes all tests on at least 2 of 3 samples, or `none`. The residency tier and the gpt-oss-120b comparison are run as well, for their own rows in the report, but are not label candidates.

**Pilot first.** Before the full run, 30 tasks per dataset are run on every tier and the pass rate per tier is reported. If the tiers do not differ meaningfully on a dataset (for example the small tier passes more than 90% of HumanEval+), the evaluation is weighted toward LiveCodeBench and the OTP-style tickets, and the full run waits for approval.

**No secrets in the cache.** The cache stores request bodies, responses, usage and test results, never request headers. A check (`make eval-check-cache`, also run by `make eval` before it writes) fails if any cached file contains an API key pattern, an `Authorization`, `x-api-key` or `X-Compliance-Token` value, a gateway key (`gw_…`) or the LiteLLM key. Every raw response, its token usage and latency, and every test result are cached under `eval/cache/`, keyed by model, parameters and prompt hash. Labelling is paid for once. The jury can re-run everything from the cache.

### 8.3 Strategies

`always-large` (the baseline), `always-small`, `always-medium`, `always-gpt-oss-120b` (comparison, not a tier), `random` (same tier mix as the router), `keyword-heuristic`, `llm-judge` (a small model rates difficulty 1 to 5; evaluation only), `router`, `router+cascade`, `oracle` (perfect labels, upper bound).

### 8.4 Metrics

| Group | Metrics |
|---|---|
| Routing | Accuracy, macro-F1, one-vs-rest ROC-AUC, confusion matrix, calibration curve |
| Quality | pass@1 on the test split |
| Efficiency | Input and output tokens, cost in USD, p50 and p95 latency, compute seconds of the local tier |
| Headline | % of always-large quality retained, % of cost saved |
| Reproducibility | 5 runs from the cache and 2 live runs: standard deviation, share of identical routing decisions (target 100% from the cache) |
| Overhead | Routing time in the gateway, p50 and p95 (target under 10 ms p95 without the cascade) |

### 8.5 Output

`make eval` writes `eval/reports/<timestamp>/report.md`, `results.json` and charts (cost versus pass rate for all strategies, τ sweep, confusion matrix, calibration), and updates `eval/reports/latest/`. `make eval-quick` runs 50 tasks in under 2 minutes for CI and demos.

Without real model responses in the cache, `make eval-quick` runs against the simulator. Those reports carry `"source": "simulator"` and a visible banner in `report.md` and the console. They check the pipeline, not the router.

## 9. Console: Routing section

Shown only when routing is enabled. Built from the existing components (`ui.tsx`, `charts.tsx`) and the existing teal accent, with one fixed colour per tier used in every chart and badge.

| Page | Content |
|---|---|
| Overview | Savings today (USD and %), quality retained (from the latest evaluation), tier mix, escalation rate, requests kept local by the residency rule, savings over time |
| Decisions | Recent routed requests: time, tool, user, tier, p_success, reason, escalations, cost, baseline cost. A row opens the existing interaction detail with a new Routing panel and the trace link |
| Benchmark | Cost versus pass rate chart, strategy table, confusion matrix and calibration from the latest `results.json`, and a "Run quick benchmark" button (admin) |
| Policy | Per policy: mode, τ with a preview from the test split, tier mapping, residency rule, cascade, budget |

Every chart has a title, labelled axes with units, and a one-line caption. Empty, loading and error states on every page. Light and dark themes, 1280 px and phone widths. Copy is specific: "Routed to small: short rename task, p=0.93".

## 10. Failure behaviour

| Failure | Behaviour |
|---|---|
| LiteLLM configuration missing or invalid | Routing is off and the error is logged once; requests are forwarded as without routing. `GET /api/routing/status` shows the error |
| A policy's stored routing block is invalid | Routing is off for that policy and the error is logged |
| Classifier artifact missing or invalid | Route to `tier-large`, reason `fallback` |
| Feature or embedding error | Route on the features that worked; if none, `tier-large` |
| LiteLLM unreachable | 502, as today for an unreachable provider. Recorded with the route |
| A tier unavailable | LiteLLM fallback to the next tier; the record shows the tier that answered |
| Sandbox unreachable or timed out | No escalation; the answer is returned and the test result is "not run" |
| Routing takes longer than its budget | The decision is still applied; the time is recorded and reported |

## 11. Security and privacy

- Routing runs after masking and never sees removed values.
- Model output is executed only in the sandbox, never in the gateway.
- The residency rule keeps sensitive requests on the on-prem model and records why.
- Every routing decision is in the signed ledger and the trace.
- Tests supplied by a caller are treated as untrusted code and run only in the sandbox.

## 12. Decisions from the design review

1. **Tiers.** Small `llama-3.1-8b-instant` and medium `openai/gpt-oss-20b` on Groq. Large: a frontier model through its own API (Claude Sonnet 5.5 in `config.yaml`; an OpenAI model can replace it). `openai/gpt-oss-120b` is kept as an extra comparison strategy in the evaluation, not as a tier. Local: `qwen2.5-coder:1.5b`, labelled as the residency tier, not a quality tier. Reasoning tokens of the gpt-oss models count in cost. Prices are confirmed on the providers' pages (section 4.3 shows which are confirmed so far).
2. **Labelling budget.** A paid Groq developer account, one run. Before it, a 30-task pilot per dataset with pass rates per tier (section 8.2). If the tiers do not differ meaningfully on a dataset, the evaluation is weighted toward LiveCodeBench and the OTP-style tickets, and the full run waits for approval.
3. **Server.** 16 GB (m7i-flex.xlarge). Llama Guard is off in the routing compose override.
4. **Where the labelling runs.** On the server, with one command. The cache it produces is committed, and a check makes sure it contains no keys, headers or gateway credentials (section 8.2).

## 13. Plan

Each phase ends with a stop and a review.

| Phase | Deliverable | Status |
|---|---|---|
| 1 | This design | Done |
| 2 | LiteLLM in the stack through `docker-compose.routing.yml`, forwarding of enforced routes through the tier groups against the simulator, routing block on the policy, hook in the proxy that is a no-op when off. All existing tests pass | Done |
| 3 | Evaluation harness: datasets, cached runs, pilot, labels, baselines, first cost versus pass rate chart with the `always-*`, `random` and `oracle` strategies, cache secret check. `docs/EVALUATION.md` | Next |
| 4 | Router: features, classifier, calibration, decision rule, budget rule, shadow mode on real traffic. Evaluation re-run | |
| 5 | Cascade and sandbox | |
| 6 | Console Routing section, with screenshots in both themes | |
| 7 | `scripts/demo-routing.sh`, README section and architecture update, final full evaluation, headline numbers in `eval/reports/latest/report.md` | |

### 13.1 What phase 2 checked

- The 51 existing tests pass unchanged. 50 routing tests cover off, shadow, enforce, pinning, residency, fallback pricing, streaming, the three protocols, blocked requests, an unreachable LiteLLM, a broken tier file, the policy API and the units. Coverage of `app/routing` is 100%; `ruff` and `mypy --strict` are clean on it (`make routing-test`).
- With routing off, the package is not imported, no route endpoint exists, and the forwarded body, headers and token are the same bytes as before, even when a policy has a stored routing block.
- The stack with `docker-compose.routing.yml` and the simulator tiers was started from images built from this branch: the gateway, LiteLLM 1.109.1 and the tier simulator were healthy, and chat, streaming chat, Anthropic messages (streaming and not) and the Responses API went through LiteLLM to the right groups. The ledger verified.
- A database created by the current `main` image was started with this branch: the new columns were added, and the ledger, old entries and new routed entries, verified.

These are functional checks against the simulator. They say nothing about routing quality or savings.

## 14. Running it

Simulator tiers, no API key:

```bash
docker compose -f docker-compose.yml -f docker-compose.routing.yml up -d --build
```

Real tiers on a live installation (after `scripts/setup-live.sh`):

```bash
./scripts/setup-routing.sh
```

```bash
docker compose up -d --build
```

Routing is then available but off for every policy. Switch a policy to shadow first. Sign in as an administrator:

```bash
curl -c cookies.txt http://localhost:8080/api/auth/login -H 'Content-Type: application/json' -d '{"email": "<admin email>", "password": "<password>"}'
```

Take the policy's current fields and add the routing block:

```bash
curl -s -b cookies.txt http://localhost:8080/api/policies | jq '.items[] | select(.name == "Standard") | {id, body: {name, description, mode, rules, custom_terms, routing: {mode: "shadow"}}}' > policy.json
```

```bash
curl -b cookies.txt -X PUT "http://localhost:8080/api/policies/$(jq -r .id policy.json)" -H 'Content-Type: application/json' -d "$(jq .body policy.json)"
```

The console Routing pages (phase 6) will replace this step. `GET /api/routing/status` shows the tiers, models and prices the gateway loaded.

## 15. Known limits (first version)

- Cascade only for non-streaming requests with tests, and only for Python.
- The classifier learns from public benchmarks and the ticket set. How well that carries over to a company's own work has to be checked on its own traffic, starting in shadow mode.
- Token counts for the routing features are estimated, not taken from each model's tokenizer.
- LLM-judge routing is evaluated but not offered in the gateway, because it adds a model call to every request.
