# Round 2 content pack: Conformance Router (team Parity AI)

Material for the 10 slides. Every number comes from a file in this repository:

- pilot report: `eval/reports/latest-pilot/` (97 tasks, 7 models, graded in the sandbox);
- router study: `eval/reports/latest-router-pilot/` (labels recomputed for the price-ordered ladder
  from the same graded results, no new model calls);
- business case: `docs/deck/business-case.md`, inputs in `business-case.yaml`;
- Foundry facts: Microsoft Learn, "What is model router?" and "How model router works" (both dated
  18 Nov 2026, read 30 Nov 2026).

Pilot numbers are **preliminary**: one answer per task and model, on Amazon Bedrock models, not on
OTP's models.

Files: `routing-flow.png` (diagram, 3200 x 1800), `routing-flow.svg` (editable), `business-case.md`.

---

## 1. Problem and business value

**Problem.** Developers send every coding request to the strongest model, although cheap models solve
most coding tasks.

**Evidence (pilot, preliminary).** On 97 coding tasks:

| Model | Pass rate (95% CI) | Cost per 1,000 tasks |
|---|---|---|
| gpt-oss-20b (cheapest model tested) | 77.3% (69.1 to 84.5) | USD 0.44 |
| Claude Sonnet 4.6 (most expensive model tested) | 80.4% (72.2 to 87.6) | USD 9.50 |

gpt-oss-20b costs 4.6% of Sonnet 4.6 per task. The difference in pass rate is −3.1 points, and its
95% paired interval (−9.3 to +3.1) includes zero.

**No single model is best on every suite** (pass rate per suite, best in bold):

| Suite | Qwen3 Coder 30B | gpt-oss-20b | gpt-oss-120b | Qwen3 235B | Devstral 2 | Haiku 4.5 | Sonnet 4.6 |
|---|---|---|---|---|---|---|---|
| BigCodeBench-Hard | **47%** | 32% | 42% | 32% | 32% | 37% | 37% |
| HumanEval+ | 90% | 90% | 90% | **95%** | **95%** | **95%** | 85% |
| LiveCodeBench | 40% | 85% | **90%** | 65% | 30% | 65% | 85% |
| MBPP+ | 94% | 94% | **100%** | 94% | 94% | 83% | **100%** |
| Bank tickets | 50% | 85% | 85% | 85% | 55% | 75% | **95%** |

**Value.** Routing each request to the cheapest model that is likely enough. With Azure's public EU list
prices, GPT-5.6 Luna costs 10% of GPT-6.1 Sol per request. How much that saves depends on one number
still to be measured on OTP's models: the share of requests the cheapest model handles (slide 7).

## 2. Solution in one diagram

`routing-flow.png`: request → Conformance gateway (identity, one strict data rule set) → router
(difficulty class with calibrated probabilities, quality dial τ) → model registry (cheapest model that
serves the class) → Azure AI Foundry or local model through LiteLLM → answer. Every decision is logged.
One step; no re-routing.

## 3. Router: difficulty class, calibrated probabilities, τ (innovation)

- The router does not pick a model. It predicts the **difficulty class** of the request (small, medium,
  large) with **probabilities**, for example small 0.72, medium 0.21, large 0.07.
- **τ is the bank's quality dial.** The router picks the smallest class whose probability of being
  enough reaches τ. Raise τ and more requests go to larger models; lower it and more go to cheaper
  ones. One number, set by the bank, recalibrated on the bank's own data.
- **Model-agnostic labels.** A task's class is the smallest price step that solves it. At OTP the same
  classes map to OTP's models, and τ is recalibrated on OTP's data. Whether classes learned on one set
  of models carry over to another is measured at OTP, not assumed.
- Features come only from the request itself (instruction, code, task type), so the router applies to
  requests it has never seen.

## 4. Model registry: OTP's models plug in without code changes (scalability)

- One configuration file lists each model: which classes it may serve and its price.
- The registry sends each class to the **cheapest model allowed for it**. Swapping, adding or repricing a
  model is a config change.
- Example with Azure's public prices: GPT-6.1 Sol is cheaper per token than GPT-5.6 Terra, so the
  registry automatically sends medium requests to GPT-6.1 Sol. Nobody has to notice that by hand.
- Ships with `registry.otp.yaml` for GPT-5.6 Luna, Terra and Sol, GPT-6.1, and the local 27B, 180B and
  320B models. OTP's own prices stay empty until OTP provides them.

## 5. What is new compared with existing routers

| | Conformance Router | Azure AI Foundry model router | LiteLLM complexity_router (beta) | LangSmith |
|---|---|---|---|---|
| What it decides | Difficulty class per request, learned from the bank's own task results | Model per request: ranks the eligible models in its pool by the request text | Tier per request: weighted keyword and length rules, or a bundled success model (heuristic_v2), or an LLM or custom classifier | Not a router: tracing and evaluation (to verify) |
| Quality control | Continuous dial τ on calibrated probabilities | Three routing modes: Balanced (default), Quality, Cost; per-request override in preview | Score boundaries, or a success threshold (0.75 by default) for heuristic_v2 | n/a |
| Which models | Any model LiteLLM reaches: Azure AI Foundry and the bank's local models | Models in its pool (45 as of 18 Nov 2026), or a subset the bank chooses | Any LiteLLM deployment | n/a |
| Trained on the bank's tasks | Yes, and τ recalibrated on them | Trained by Microsoft; recalibrates when the bank picks a subset | No (heuristic_v2 uses a bundled public dataset) | n/a |
| What is logged per request | Class, probabilities, τ, model and cost, in the governance console | The `model` field names the model that answered; with a preview header also the mode and the models tried | Tier and cause; heuristic_v2 also its four probabilities | Traces |
| Data rules before the model | Secrets and personal data masked at the gateway | One content filter per deployment | Through LiteLLM guardrails, if configured | n/a |
| Extra fee | None | Routing fee per 1M input tokens | None | n/a |

**We do not replace LiteLLM.** Our router is also packaged as a LiteLLM classifier plugin, so OTP can run
it inside its existing LiteLLM gateway (slide 8).

Sources: Microsoft Learn, [What is model router?](https://learn.microsoft.com/azure/foundry/openai/concepts/model-router)
and [How model router works](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-router-how-it-works),
both dated 18 Nov 2026; LiteLLM 1.109.1 source, `router_strategy/complexity_router/README.md`. The
LangSmith column is not yet checked against its documentation.

## 6. Pilot evidence (preliminary)

Setup: 97 coding tasks (HumanEval+, MBPP+, LiveCodeBench, BigCodeBench-Hard, 20 bank tickets in English
and Hungarian), 7 models on Amazon Bedrock EU, one answer each, graded by running real tests in an
isolated sandbox.

**Cheap models solve most tasks** (all 97 tasks, including 8 that no model solves):

| Always this model | Pass rate (95% CI) | Cost per 1,000 tasks |
|---|---|---|
| gpt-oss-20b | 77.3% (69.1 to 84.5) | USD 0.44 |
| gpt-oss-120b | 81.4% (73.2 to 88.7) | USD 0.76 |
| Claude Sonnet 4.6 | 80.4% (72.2 to 87.6) | USD 9.50 |

**Upper bound, not a strategy:** picking the best of all 7 models for each task, with the answers
already known, passes 87.6% (80.4 to 93.8) at USD 0.75 per 1,000 tasks.

**The development ladder, ordered by price:** small = gpt-oss-20b, medium = gpt-oss-120b, large =
Sonnet 4.6. A task's label is the cheapest step that solves it.

| Suite | Small | Medium | Needs large | Solved only by a model outside the ladder | Solved by no model | Total |
|---|---|---|---|---|---|---|
| BigCodeBench-Hard | 6 | 2 | 2 | 2 | 7 | 19 |
| HumanEval+ | 18 | 0 | 0 | 2 | 0 | 20 |
| LiveCodeBench | 17 | 1 | 0 | 1 | 1 | 20 |
| MBPP+ | 17 | 1 | 0 | 0 | 0 | 18 |
| Bank tickets | 17 | 2 | 1 | 0 | 0 | 20 |
| **All** | **75** | **6** | **3** | **5** | **8** | **97** |

On the 84 tasks the ladder solves (the 13 others fail under every ladder strategy and are left out):

| Strategy | Pass rate | Cost per 1,000 tasks |
|---|---|---|
| Always small (gpt-oss-20b) | 89.3% | USD 0.42 |
| Always medium (gpt-oss-120b) | 94.0% | USD 0.73 |
| Always large (Sonnet 4.6) | 92.9% | USD 6.36 |
| LiteLLM complexity_router, heuristic (default settings) | 94.0% | USD 1.37 |
| LiteLLM complexity_router, heuristic_v2 (default settings) | 91.7% | USD 0.64 |
| Our router v0, τ 0.7 | 94.0% | USD 0.96 |
| Perfect 3-step router (labels known; upper bound) | 100% | USD 0.62 |

**Reading:** on these tasks no router yet beats "always medium" (94.0% at USD 0.73). Neither LiteLLM
classifier nor our router v0 is worth using here: the pilot has too few tasks that need more than the
cheapest model (9 of 84). Our router v0 fails its own checks (accuracy 81.0%, 95% CI 72.6 to 89.3,
against 89.3% for always small), so it stays out of the slides; τ was also chosen on the same tasks.
For speaker notes only: "the pilot shows the cheap model is enough for most tasks; the labelling run
adds the bug-fix and refactor tasks where the classes separate".

## 7. Business case: a sensitivity scenario, to be measured on OTP's models

Savings depend on one unknown: the share of requests the cheapest OTP model (GPT-5.6 Luna) handles as
well as the strongest one. Requests it cannot handle stay on the strongest model. Azure EU list prices
(retrieved 30 Nov 2026); 4,000 input and 800 output tokens per request; 21 working days. The pilot
shares are not used: they come from other models.

| Share handled by GPT-5.6 Luna | Saved vs always GPT-6.1 Sol | Saved vs always GPT-5.6 Sol |
|---|---|---|
| 50% | 45% | 47% |
| 65% | 58% | 61% |
| 75% | 67% | 71% |

1,000 developers, baseline GPT-6.1 Sol, EUR per year saved:

| Use | Requests per developer per day | Always GPT-6.1 Sol | Saved at 50% | Saved at 65% | Saved at 75% |
|---|---|---|---|---|---|
| Chat assistant | 20 | 86,869 | 39,055 | 50,771 | 58,582 |
| Mixed | 100 | 434,347 | 195,275 | 253,857 | 292,912 |
| Agentic coding | 300 | 1,303,042 | 585,824 | 761,572 | 878,737 |

Headline for the slide: **if GPT-5.6 Luna can handle half of the requests, routing saves 45% of the
model spend against always GPT-6.1 Sol; at 75%, 67%. The share is what we measure on OTP's models.**
Not priced: quality lost by misrouting (measured in the evaluation) and local models (OTP's
infrastructure). All assumptions are in `business-case.md`.

## 8. Integration into OTP (feasibility)

- **Inside OTP's existing LiteLLM gateway**: our router is packaged as a LiteLLM classifier plugin
  (`deploy/litellm/plugins/`). Checked with the LiteLLM 1.109.1 package (mock answers, no network): the
  plugin loads from the proxy config, passes LiteLLM's plugin check, and requests reach the tier it
  chose. A plugin fault sends the request to the strongest tier. Not yet run in a live proxy.
- **Azure AI Foundry and Azure OpenAI** through LiteLLM, with API key and Entra ID (service principal)
  authentication. Status: being built; live test pending an Azure AI Foundry resource.
- **Local models** (27B, 180B, 320B) through the same LiteLLM, registered in the model registry.
- **Data adapter**: `make otp-run` loads OTP's dataset from a mapping file and produces the accuracy and
  cost report at the final.
- **Shadow mode first**: the router decides and logs, traffic is unchanged until OTP switches it on.
- Or with the full Conformance gateway: one strict data rule set, signed audit log, OpenTelemetry traces.

## 9. Evaluation plan to the final

- **Task types first**: bug fixes, refactors and new features (bank tickets plus about 30 new multi-file
  ones, HumanEvalFix, CanItEdit); contest problems reduced to a small slice.
- **Labelling run** on the rebalanced set from 7 December (capped at USD 15), three answers per task.
- **Baselines**: always cheapest, always strongest, LiteLLM complexity_router, and Foundry's model router
  once an Azure resource exists.
- **Metrics**: routing accuracy, macro-F1, ROC-AUC, calibration (ECE, Brier), cost saved and quality kept
  against always the strongest model. Tasks no model solves are reported apart.
- **Generalisation**: leave-one-suite-out, the router tested on kinds of tasks it was not trained on.
- **At the final**: τ recalibrated on OTP's models and data.
- **Code quality**, one line: answers are also scanned with Bandit.

## 10. Roadmap to 21 January and team

| When | What |
|---|---|
| 6 Dec | Round 2 deck |
| 7 to 20 Dec | Labelling run, new tickets and editing benchmarks, router v1 |
| 21 Dec to 10 Jan | Azure AI Foundry and Entra ID, data adapter and `make otp-run`, plugin in a live LiteLLM proxy, rehearsal on a mock template |
| 10 to 20 Jan | Console pages for routing, documentation, freeze |
| 21 Jan | Final: `make otp-run` on OTP's dataset with OTP's models |

Team Parity AI: (add names and roles).
