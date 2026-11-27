# Routing (design)

Status: **design for review, nothing implemented yet.** This document is written before the code, as phase 1 of the plan below. Sections marked *to verify* depend on a fact that is checked during implementation.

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

| Module | Responsibility |
|---|---|
| `routing/tiers.py` | Loads the tier list (`tier-small`, `tier-medium`, `tier-large`, `tier-local`) and their prices from the LiteLLM configuration, the single source of truth. Cost estimates for a tier |
| `routing/features.py` | Cheap features of a request (5.1). Pure Python plus an optional cached embedding. Budget: under 5 ms |
| `routing/classifier.py` | Loads a versioned model artifact and returns calibrated P(success) per tier. No pickle at runtime (5.2) |
| `routing/policy.py` | The policy's routing block: parsing, defaults, validation |
| `routing/router.py` | `plan()`: hard rules, then the classifier and the decision rule; returns a `RouteDecision` with tier, alias, reason, p_success, τ |
| `routing/cascade.py` | Verify and escalate for non-streaming requests with tests (6). Calls the sandbox, never executes code itself |
| `routing/telemetry.py` | Adds `conformance.route.*` attributes to the existing span |
| `routing/api.py` | Console endpoints for the Routing pages |
| `routing/models/` | Versioned classifier artifacts (`router-<version>.json`) with the training config hash |
| `sandbox/` (service) | Runs code against tests in an isolated container (6.2) |
| `eval/` | Datasets, labelling, training, strategies, metrics, reports (8) |

### 4.1 Policy routing block

A new nullable JSON column `routing` on `policies`. Missing or `null` means off.

```json
{
  "mode": "off | shadow | enforce",
  "tau": 0.85,
  "allow_pinning": false,
  "pinnable_models": [],
  "data_residency": true,
  "cascade": false,
  "max_escalations": 2,
  "monthly_budget_usd": null,
  "tiers": {"small": "tier-small", "medium": "tier-medium", "large": "tier-large", "local": "tier-local"}
}
```

Policies are shared by tools, so a tool gets routing by using a policy with routing on. The console's Routing policy page lists each policy with the tools that use it.

### 4.2 Configuration

| Setting | Default | Meaning |
|---|---|---|
| `ROUTING_ENABLED` | `false` | Master switch. Off means the routing package is not loaded |
| `ROUTING_UPSTREAM_URL` | `http://litellm:4000` | LiteLLM proxy, used only for enforced routes |
| `ROUTING_UPSTREAM_KEY` | from the override | LiteLLM master key |
| `ROUTING_TIERS_FILE` | `/etc/conformance/litellm.yaml` | The LiteLLM configuration, read for tiers and prices |
| `ROUTING_MODEL` | `routing/models/router-latest.json` | Classifier artifact |
| `ROUTING_EMBEDDINGS` | `true` | Use the sentence embedding feature |
| `SANDBOX_URL` | `http://sandbox:8080` | Test sandbox for the cascade |

### 4.3 LiteLLM

`deploy/litellm/config.yaml` defines four model groups and their fallbacks:

```yaml
model_list:
  - model_name: tier-small            # each group can hold several deployments
    litellm_params: {model: groq/llama-3.1-8b-instant, api_key: os.environ/GROQ_API_KEY}
    model_info: {input_cost_per_token: ..., output_cost_per_token: ...}
  - model_name: tier-medium
    litellm_params: {model: groq/openai/gpt-oss-20b, api_key: os.environ/GROQ_API_KEY}
  - model_name: tier-large
    litellm_params: {model: groq/openai/gpt-oss-120b, api_key: os.environ/GROQ_API_KEY}
  - model_name: tier-local
    litellm_params: {model: ollama_chat/qwen2.5-coder:1.5b, api_base: http://ollama:11434}
router_settings:
  fallbacks: [{tier-small: [tier-medium]}, {tier-medium: [tier-large]}]
```

LiteLLM fallbacks handle availability (rate limits, outages). The cascade handles quality. A request that LiteLLM moved to a larger tier because of an outage is recorded with the tier that actually answered.

`deploy/litellm/config.simulator.yaml` maps the four tiers to the bundled simulator, so the stack and the demo run without any API key.

The proposed mapping above uses Groq because the server already has a Groq key. It is only a proposal: see the open decisions in section 12. Prices are read from this file, so the gateway, LiteLLM and the evaluation use the same numbers.

*To verify:* the LiteLLM release to pin, and that its `/v1/messages` endpoint (Anthropic format, used by Claude Code) routes to any model group. If it does not, Anthropic-protocol requests are routed only to Anthropic-compatible tiers.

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

| Order | Rule | Effect | Recorded reason |
|---|---|---|---|
| 1 | **Data residency.** Detection found credentials, secrets, card numbers, IBANs, national IDs, health information, or a custom term marked confidential | Forced to `tier-local` (on-prem). Never escalated to a cloud tier | `data_residency` |
| 2 | **Pinning.** The client asked for a model that is not a tier alias, and the policy allows pinning that model | Forwarded to that model through LiteLLM | `pinned` |
| 3 | **Budget.** The tool has used its monthly budget | One tier lower than the classifier's choice, and a budget alert through the existing alert engine | `budget` |
| 4 | Classifier and decision rule | Section 5.3 | `classifier` |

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

New nullable columns on the request record: `route_mode`, `route_tier`, `route_alias`, `route_reason`, `route_p_success`, `route_tau`, `route_escalations`, `route_cost_usd`, `route_baseline_cost_usd`, `route_saved_usd`, `route_ms`, `route_requested_model`. They are added by the existing additive migration.

**Ledger.** The route fields are added to a record's ledger payload only when the record was routed. Records without routing produce exactly today's payload, so every existing ledger entry still verifies.

**Trace attributes**, added to the existing span: `conformance.route.tier`, `conformance.route.reason`, `conformance.route.p_success`, `conformance.route.tau`, `conformance.route.escalations`, `conformance.route.baseline_cost_usd`, `conformance.route.saved_usd`, `conformance.route.mode`.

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

Every tier answers every task at temperature 0, k=3 samples. Label = the cheapest tier that passes all tests on at least 2 of 3 samples, or `none`. Every raw response, its token usage and latency, and every test result are cached under `eval/cache/`, keyed by model, parameters and prompt hash. Labelling is paid for once. The jury can re-run everything from the cache.

### 8.3 Strategies

`always-large` (the baseline), `always-small`, `always-medium`, `random` (same tier mix as the router), `keyword-heuristic`, `llm-judge` (a small model rates difficulty 1 to 5; evaluation only), `router`, `router+cascade`, `oracle` (perfect labels, upper bound).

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

## 12. Open decisions

These need an answer before or during the phases below.

1. **Models for the tiers.** Proposal, on Groq with the key the server already has: small `llama-3.1-8b-instant`, medium `openai/gpt-oss-20b`, large `openai/gpt-oss-120b`. Local: `qwen2.5-coder:1.5b` in Ollama on CPU. Reported prices are about $0.05 per million input tokens for small, $0.075/$0.30 per million (input/output) for medium and $0.15/$0.60 for large: to be confirmed on Groq's model page. An alternative is OpenAI's nano, mini and full models.
2. **Labelling budget.** About 540 tasks × 3 tiers × 3 samples is about 4,900 model calls (roughly 2.5 million tokens). At the prices above that is around one US dollar, but the Groq free tier's daily request limits would stretch it over several days. A paid Groq developer account makes it a single run.
3. **Server size.** The routing stack adds LiteLLM, the sandbox and, for the local tier, an Ollama model. With the existing stack and Llama Guard this needs more than the current 8 GB. Either 16 GB (m7i-flex.xlarge) or no Llama Guard while routing.
4. **Where the real labelling runs.** It needs the API keys, so it runs on the server, not in the development sandbox. The cache it produces is committed to the repository (compressed), so every later run is reproducible without keys.

## 13. Plan

Each phase ends with a stop and a review.

| Phase | Deliverable |
|---|---|
| 1 | This design |
| 2 | LiteLLM in the stack through `docker-compose.routing.yml`, forwarding of enforced routes through three tier groups against the simulator, routing block on the policy, hook in the proxy that is a no-op when off. All existing tests pass |
| 3 | Evaluation harness: datasets, cached runs, labels, baselines, first cost versus pass rate chart with the `always-*`, `random` and `oracle` strategies. `docs/EVALUATION.md` |
| 4 | Router: features, classifier, calibration, decision rule, hard rules, shadow mode, records, ledger and telemetry. Evaluation re-run |
| 5 | Cascade and sandbox |
| 6 | Console Routing section, with screenshots in both themes |
| 7 | `scripts/demo-routing.sh`, README section and architecture update, final full evaluation, headline numbers in `eval/reports/latest/report.md` |

## 14. Known limits (first version)

- Cascade only for non-streaming requests with tests, and only for Python.
- The classifier learns from public benchmarks and the ticket set. How well that carries over to a company's own work has to be checked on its own traffic, starting in shadow mode.
- Token counts for the routing features are estimated, not taken from each model's tokenizer.
- LLM-judge routing is evaluated but not offered in the gateway, because it adds a model call to every request.
