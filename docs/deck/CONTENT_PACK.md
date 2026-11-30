# Round 2 content pack: Conformance Router

Material for the 10 slides. Every number comes from a file in this repository: the pilot report
(`eval/reports/latest-pilot/`), the router study (`eval/reports/latest-router-pilot/`) or the business
case (`docs/deck/business-case.md`, inputs in `business-case.yaml`). Pilot numbers are **preliminary**.

Files: `routing-flow.png` (diagram, 3200 x 1800), `routing-flow.svg` (editable), `business-case.md`.

---

## 1. Problem and business value

**Problem.** Developers send every coding request to the strongest model, although most requests (small
bug fixes, refactors, routine features) are solved just as well by a much cheaper model.

**Evidence (pilot, preliminary).** In our pilot, 64% of the tasks (62 of 97) were already solved by the
smallest model we tested, and among the bank-style tickets 50% (10 of 20).

**Value.** Price per request for the same work, from Azure's public list prices (EU Data Zone):
GPT-6.1 costs about 10 times as much per request as GPT-5.6 Luna (EUR 0.0172 against 0.0017 at 4,000
input and 800 output tokens).

| 1,000 developers, bank-ticket mix | Always GPT-6.1 | Saved with routing (ideal) | Saved (router at half the ideal) |
|---|---|---|---|
| Chat assistant use, 20 requests/day | EUR 87k/year | EUR 39k/year (45%) | EUR 20k/year (22%) |
| Mixed use, 100 requests/day | EUR 434k/year | EUR 195k/year | EUR 98k/year |
| Agentic coding, 300 requests/day | EUR 1.30M/year | EUR 586k/year | EUR 293k/year |

Assumptions are listed in `business-case.md` (requests per day, tokens per request, task mix, which
model serves which class). Local models are not priced; routing to them raises the saving further.

## 2. Solution in one diagram

`routing-flow.png`: request → Conformance gateway (identity, one strict data rule set) → router
(difficulty class with calibrated probabilities, quality dial tau) → model registry (cheapest model that
serves the class) → Azure AI Foundry or local model through LiteLLM → answer. Every decision is logged.
One step; no re-routing.

## 3. Router: difficulty class, calibrated probabilities, tau (innovation)

- The router does not pick a model. It predicts the **difficulty class** of the request (small, medium,
  large) with **probabilities**, for example small 0.72, medium 0.21, large 0.07.
- **Tau is the bank's quality dial.** The router picks the smallest class whose probability of being
  enough reaches tau. Raise tau and more requests go to larger models; lower it and more go to cheaper
  ones. One number, set by the bank, recalibrated on the bank's own data.
- **Model-agnostic labels.** A task's class is the smallest tier that solves it. At OTP the same classes
  map to OTP's models, and tau is recalibrated on OTP's data. The risk that classes learned on one set of
  models shift on another is measured, not assumed (slide 9).
- Features come only from the request itself (instruction, code, task type), so the router applies to
  data it has never seen.

## 4. Model registry: OTP's models plug in without code changes (scalability)

- One configuration file lists each model: which classes it may serve and its price.
- The registry sends each class to the **cheapest model allowed for it**. Swapping, adding or repricing a
  model is a config change.
- Example with Azure's public prices: GPT-6.1 Sol is cheaper per token than GPT-5.6 Terra, so the
  registry automatically sends medium requests to GPT-6.1. Nobody has to notice that by hand.
- Ships with `registry.otp.yaml` for GPT-5.6 Luna, Terra and Sol, GPT-6.1, and the local 27B, 180B and
  320B models. OTP's own prices stay empty until OTP provides them.

## 5. What is new compared with existing routers

| | Conformance Router | Azure AI Foundry model router | LiteLLM router | LangSmith |
|---|---|---|---|---|
| What it decides | Difficulty class per request, from the bank's own task data | Model per prompt, from Microsoft's routing | Deployment per request by load, latency, cost or rules you configure | Not a router: tracing and evaluation |
| Quality control | Continuous dial tau, calibrated probabilities | Three modes: Balanced, Cost, Quality | Fallbacks and budgets | n/a |
| Models | Any: Azure AI Foundry and local models, through LiteLLM | Microsoft's supported model pool | Any | n/a |
| Trained on the bank's tasks | Yes, and recalibrated on them | No | No | n/a |
| Auditable per request | Class, probabilities, tau, model and cost logged in the governance console | Chosen model returned in the response | Logs | Traces |
| Data rules before the model | Yes: secrets and personal data masked at the gateway | No | No | No |

Sources: [Foundry model router](https://learn.microsoft.com/azure/foundry/openai/concepts/model-router),
[how it works](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-router-how-it-works).
Check the LiteLLM and LangSmith rows against their current documentation before the deck is final.

## 6. Pilot evidence (preliminary)

Setup: 97 coding tasks (HumanEval+, MBPP+, LiveCodeBench, BigCodeBench-Hard, 20 bank tickets in English
and Hungarian), 7 models on Amazon Bedrock EU, one answer each, graded by running real tests in an
isolated sandbox. Total cost about USD 1.6.

| Strategy | Pass rate (95% CI) | Cost per 1,000 tasks |
|---|---|---|
| Always the large model (Claude Sonnet 4.6) | 80.4% (72.2 to 87.6) | USD 9.50 |
| Always gpt-oss-120b | 81.4% (73.2 to 88.7) | USD 0.76 |
| Perfect router (ceiling, upper bound, not a result) | 87.6% (80.4 to 93.8) | USD 0.75 |

| Pass rate | Small (Qwen3 Coder 30B) | Medium (gpt-oss-120b) | Large (Sonnet 4.6) |
|---|---|---|---|
| **Bank tickets** | **50%** | **85%** | **95%** |
| Contest problems (LiveCodeBench) | 40% | 90% | 85% |
| HumanEval+ (easy functions) | 90% | 90% | 85% |

The strongest finding: easy benchmarks do not separate the models, bank tasks do. The ceiling is the
headroom a router can aim for, not a result.

**Router v0: leave it out of the deck.** Trained on the 97 pilot tasks, it does not yet beat "always
small" (accuracy 60.8%, 95% CI 51.5 to 71.1, against 63.9%), beats the majority class on only 1 of 5
held-out suites, and varies between 53% and 65% across cross-validation repeats, although it carries
some signal (ROC-AUC 0.71). For speaker notes only: "a first router trained on 97 tasks shows signal but
needs the labelled bug-fix, refactor and feature set we are building now".

## 7. Business case

See slide 1 and `business-case.md`: savings for 100, 500 and 1,000 developers, two baselines (always
GPT-6.1 and always GPT-5.6 Sol), the router at full and at half effectiveness, and sensitivity to request
size and usage intensity. Headline for the slide: **routing the bank-ticket mix saves 45% of the
model spend against always GPT-6.1 at ideal routing, 22% at half effectiveness; the euro amount scales
with usage, from about EUR 20k to EUR 586k a year for 1,000 developers.**

## 8. Integration into OTP (feasibility)

- **Azure AI Foundry and Azure OpenAI** through LiteLLM, with API key and Entra ID (service principal)
  authentication. Status: being built; live test pending an Azure AI Foundry resource.
- **Local models** (27B, 180B, 320B) through the same LiteLLM, registered in the model registry.
- **Data adapter**: `make otp-run` loads OTP's dataset from a mapping file and produces the accuracy and
  cost report within hours at the final.
- **Shadow mode first**: the router decides and logs, traffic is unchanged until OTP switches it on.
- Runs inside the Conformance governance gateway: one strict data rule set, signed audit log,
  OpenTelemetry traces.

## 9. Evaluation plan to the final

- **Task types first**: bug fixes, refactors and new features (bank tickets plus about 30 new multi-file
  ones, HumanEvalFix, CanItEdit); contest problems reduced to a small slice.
- **Labelling run** on the rebalanced set from 7 December (capped at USD 15), three answers per task.
- **Metrics**: routing accuracy, macro-F1, ROC-AUC, calibration (ECE, Brier), cost saved and quality
  kept against always the strongest model.
- **Generalisation**: leave-one-suite-out, the router tested on kinds of tasks it was not trained on.
- **At the final**: tau recalibrated on OTP's models and data.
- **Code quality**, one line: answers are also scanned with Bandit; SecurePass@1 of the large model in the
  pilot 79.4%.

## 10. Roadmap to 21 January and team

| When | What |
|---|---|
| 6 Dec | Round 2 deck |
| 7 to 20 Dec | Labelling run, new tickets and editing benchmarks, router v1 |
| 21 Dec to 10 Jan | Azure AI Foundry and Entra ID, data adapter and `make otp-run`, rehearsal on a mock template |
| 10 to 20 Jan | Console pages for routing, documentation, freeze |
| 21 Jan | Final: `make otp-run` on OTP's dataset with OTP's models |

Team: (add names and roles).
