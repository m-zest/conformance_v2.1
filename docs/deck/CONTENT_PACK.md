# Round 2 content pack: Conformance Router (team Parity AI)

Material for the 10 slides, in OTP's terms:

- **Classes:** every task is **light, medium or heavy** by scope. Light: a small bug fix or edit.
  Heavy: for example a library MVP, a major refactor, a rewrite in another language. Medium: in between.
- **OTP's metric:** routing accuracy against OTP's own light/medium/heavy labels, benchmarked per
  difficulty level, on English task descriptions.
- **Cost:** every token, reasoning tokens included (billed as output), at public Azure AI Foundry list
  prices. OTP does not share internal prices.

Every number comes from a file in this repository:

- pilot: `eval/reports/latest-pilot/` (97 tasks, 7 models on Amazon Bedrock, graded in the sandbox);
- router study: `eval/reports/latest-router-scope/` (scope labels, leave-one-source-out);
- business case: `docs/deck/business-case.md`, inputs in `business-case.yaml`;
- Azure prices: Azure Retail Prices API, retrieved 30 Nov and 1 Dec 2026;
- Foundry facts: Microsoft Learn, "What is model router?" and "How model router works" (18 Nov 2026).

Pilot numbers are **preliminary**: one answer per task and model, on Bedrock models, not OTP's models.

Files: `routing-flow.png` (3200 x 1800), `routing-flow.svg` (editable), `business-case.md`.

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
95% paired interval (−9.3 to +3.1) includes zero. No single model is best on every suite (table in
slide 6).

**Value.** At Azure AI Foundry's public EU prices, GPT-5.6 Luna costs 10% of GPT-6.1 Sol per request.
Sending light work to the cheap model is where the saving is (slide 7).

## 2. Solution in one diagram

`routing-flow.png`: request → Conformance gateway (identity, one strict data rule set) → router
(light / medium / heavy with calibrated probabilities, quality dial τ) → model registry (which model may
take which class, cheapest first) → Azure AI Foundry or local model through LiteLLM → answer. Every
decision is logged. One step; no re-routing.

## 3. Router: light, medium, heavy with calibrated probabilities and τ

- The router predicts the **class of the task** from its description, with probabilities, for
  example light 0.72, medium 0.21, heavy 0.07. Classes follow OTP's definition: the scope of the work.
- **τ is the bank's quality dial.** The router picks the lightest class whose probability of being
  enough reaches τ. Raise τ and more requests go to stronger models. One number, set by the bank,
  recalibrated on OTP's labelled data.
- The router reads the task text only, so it runs on any request, in the gateway or inside LiteLLM.

## 4. Model registry: OTP decides which model may take which class

- One configuration file lists each model, the classes it may take (`serves`) and its price. A class
  means "this class and lighter"; a list names the classes exactly (`deploy/registry/README.md`).
- The registry sends each class to the **cheapest model allowed for it**.
- Prices are public Azure AI Foundry list prices (EUR, Data Zone EU). Example: GPT-6.1 Sol is cheaper
  per token than GPT-5.6 Terra, so medium requests go to GPT-6.1 Sol in the cloud-only setup.
- Local models (27B, 180B, 320B) have no public price. **Assumption, stated in the file:** each is priced
  as the Azure AI Foundry model with the closest parameter count (Codestral, gpt-oss-120b, Llama 4
  Maverick). Both scenarios are reported: with local models and cloud-only.

## 5. What is new compared with existing routers

| | Conformance Router | Azure AI Foundry model router | LiteLLM complexity_router (beta) | LangSmith |
|---|---|---|---|---|
| What it decides | Light / medium / heavy per request, trained on labelled tasks | Model per request: ranks the eligible models in its pool by the request text | Tier per request: keyword and length rules, or a bundled success model (heuristic_v2), or an LLM or custom classifier | Not a router: tracing and evaluation (to verify) |
| Quality control | Continuous dial τ on calibrated probabilities | Three routing modes: Balanced (default), Quality, Cost | Score boundaries, or a success threshold | n/a |
| Which models | Any model LiteLLM reaches, including the bank's local models; the bank sets which model may take which class | Models in its pool (45 as of 18 Nov 2026), or a subset | Any LiteLLM deployment | n/a |
| Trained on the bank's labels | Yes: retrained and τ recalibrated on OTP's light/medium/heavy labels | Trained by Microsoft; recalibrates for a chosen subset | No | n/a |
| Logged per request | Class, probabilities, τ, model and cost, in the governance console | The model that answered; with a preview header also the mode and models tried | Tier and cause | Traces |
| Data rules before the model | Secrets and personal data masked at the gateway | One content filter per deployment | LiteLLM guardrails, if configured | n/a |
| Extra fee | None | Routing fee per 1M input tokens | None | n/a |

**We do not replace LiteLLM:** the router also runs as a LiteLLM classifier plugin inside OTP's existing
gateway (slide 8).

Sources: Microsoft Learn, [What is model router?](https://learn.microsoft.com/azure/foundry/openai/concepts/model-router)
and [How model router works](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-router-how-it-works);
LiteLLM 1.109.1 source. The LangSmith column is not yet checked.

## 6. Evidence so far (preliminary)

**A. Cheap models solve most tasks** (pilot, 97 tasks, pass rate per suite):

| Suite | Qwen3 Coder 30B | gpt-oss-20b | gpt-oss-120b | Qwen3 235B | Devstral 2 | Haiku 4.5 | Sonnet 4.6 |
|---|---|---|---|---|---|---|---|
| BigCodeBench-Hard | **47%** | 32% | 42% | 32% | 32% | 37% | 37% |
| HumanEval+ | 90% | 90% | 90% | **95%** | **95%** | **95%** | 85% |
| LiveCodeBench | 40% | 85% | **90%** | 65% | 30% | 65% | 85% |
| MBPP+ | 94% | 94% | **100%** | 94% | 94% | 83% | **100%** |
| Bank tickets | 50% | 85% | 85% | 85% | 55% | 75% | **95%** |

**B. Labelled data in OTP's classes.** Every task carries a scope label from one rubric (size of the
work; `eval/conformance_eval/scope.py`):

| Source | Label from | Light | Medium | Heavy |
|---|---|---|---|---|
| SWE-bench (2,294 real GitHub issues, MIT licence) | size of the real fix | 1,254 | 652 | 388 |
| HumanEval+, MBPP+, BigCodeBench-Hard, LiveCodeBench | reference solution | 509 | 200 | 0 |
| Bank tickets (46 English, 46 Hungarian) | reference solution | 36 | 56 | 0 |
| Hand-written heavy tasks (library MVPs, major refactors, rewrites) | written as heavy | 0 | 0 | 40 |

156 LiveCodeBench tasks have no reference and no passing answer, so they have no label.

The rubric tracks human judgement: on SWE-bench Verified's 500 human time estimates, every task
estimated at more than 4 hours is heavy, and 187 of 194 "under 15 minutes" fixes are light (agreement
54.0%, Cohen's kappa 0.24).

**C. The router: generalisation is the current work.** OTP will test on tasks we have not seen, so the
only router number we report is **leave-one-source-out**: trained without a source, tested on it.
Pooled over all held-out sources the router is at 37.9% accuracy (macro-F1 0.30), below always
predicting light (57.7%); LiteLLM's heuristic_v2 is at 40.2%. With the text features we have, scope does
not yet transfer from one source to another; even within SWE-bench, issue text barely predicts the size
of the fix (accuracy 55.1% against 54.7% for always light). Next: the LLM-as-judge baseline (run
approved, about USD 1) and training on OTP's labelled data at the final.

Speaker note: "We built the measurement first, and it tells us the router is not ready. That is why we
trust it: the same harness will score the router on OTP's labels."

## 7. Business case: a sensitivity scenario, to be measured on OTP's models

Savings depend on one unknown: the share of requests the cheapest model handles as well as the
strongest. The rest stays on the strongest model. Azure AI Foundry EU list prices; every token billed,
reasoning included; 4,000 input and 800 output tokens per request; 21 working days.

| Share sent to the cheapest model | Saved, cloud-only (GPT-5.6 Luna) | Saved, with local models (local 180B) |
|---|---|---|
| 50% | 45% | 46% |
| 65% | 58% | 60% |
| 75% | 67% | 69% |

Against always GPT-6.1 Sol. The local 180B is priced as gpt-oss-120b on Azure AI Foundry (assumption).

1,000 developers, cloud-only, EUR per year saved:

| Use | Requests per developer per day | Always GPT-6.1 Sol | Saved at 50% | Saved at 65% | Saved at 75% |
|---|---|---|---|---|---|
| Chat assistant | 20 | 86,869 | 39,055 | 50,771 | 58,582 |
| Mixed | 100 | 434,347 | 195,275 | 253,857 | 292,912 |
| Agentic coding | 300 | 1,303,042 | 585,824 | 761,572 | 878,737 |

Headline: **if half of the requests can go to GPT-5.6 Luna, routing saves 45% of the model spend against
always GPT-6.1 Sol; at 75%, 67%. That share is what we measure on OTP's models.**

## 8. Integration into OTP (feasibility)

- **`make otp-run`**: reads OTP's file through a mapping (id, description, the light/medium/heavy
  label column), routes every task, and reports accuracy, macro-F1, ROC-AUC, precision and recall per
  difficulty level, and the model each class goes to in both scenarios. Built and rehearsed on a mock
  file; no model calls.
- **Inside OTP's existing LiteLLM gateway**: the router as a LiteLLM classifier plugin. Checked with the
  LiteLLM 1.109.1 package; a plugin fault sends the request to the strongest tier. Not yet run in a live
  proxy.
- **Azure AI Foundry** through LiteLLM, API key and Entra ID: being built; live test pending an Azure
  resource.
- **Shadow mode first**: the router decides and logs, traffic is unchanged until OTP switches it on.
- **Costs** count every token, reasoning included, in the gateway and in the evaluation.

## 9. Evaluation plan to the final

- **OTP's metric first:** accuracy, macro-F1 and per-level precision and recall against OTP's light,
  medium and heavy labels, on English descriptions.
- **Generalisation is the headline:** leave-one-source-out, never only cross-validation.
- **Baselines:** always light, LiteLLM complexity_router, an LLM judge reading the same text.
- **More heavy and realistic data:** SWE-bench issues and hand-written heavy tasks are in; more to come.
- **At the final:** retrain and recalibrate τ on OTP's labelled data, then `make otp-run`.
- **Cost:** all tokens, reasoning included, × public Azure AI Foundry prices, for both scenarios.

## 10. Roadmap to 21 January and team

| When | What |
|---|---|
| 6 Dec | Round 2 deck |
| 7 to 20 Dec | LLM judge baseline, router features that transfer across sources, more heavy tasks |
| 21 Dec to 10 Jan | Azure AI Foundry and Entra ID, plugin in a live LiteLLM proxy, rehearsal with `make otp-run` |
| 10 to 20 Jan | Console pages for routing, documentation, freeze |
| 21 Jan | Final: train on OTP's labels, `make otp-run` on OTP's dataset with OTP's models |

Team Parity AI: (add names and roles).
