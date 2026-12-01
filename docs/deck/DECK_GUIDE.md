# Round 2 deck guide: Conformance Router (team Parity AI)

> **Updated 1 Dec:** where this guide differs from `CONTENT_PACK.md`, the content pack wins. It uses
> OTP's framing (light/medium/heavy by scope, routing accuracy against OTP's labels, cost from all
> tokens at Azure AI Foundry prices) and reports router numbers only as leave-one-source-out.

The story, slide by slide, for the 10-slide deck. Every number is from `CONTENT_PACK.md` and the
reports behind it. Nothing here is a promise we cannot show.

## The one sentence

**"Most coding requests do not need the most expensive model. We built the router that knows which ones
do, measured it on real code that runs, and it plugs into the LiteLLM gateway OTP already uses."**

## The story in four beats

1. **The money is real.** A cheap model solved 77% of our pilot tasks; the most expensive one 80%, at
   22 times the price.
2. **We measure, we don't guess.** Every answer was run against real tests in a sandbox. Our own first
   router did not pass our own bar, and we say so. That is why the jury can trust the rest.
3. **It fits OTP on day one.** A plugin for OTP's existing LiteLLM, a registry for OTP's 7 models,
   shadow mode first, data rules before any model sees a prompt.
4. **One step away.** The machine is built. What is left is OTP's data and OTP's models, which is
   exactly what the final is for.

---

## Slide 1. Most coding requests are paid at frontier prices

**On the slide**
- Big number: **77.3% vs 80.4%**: cheapest model vs most expensive model on 97 coding tasks.
- Second number: **4.6% of the cost** (USD 0.44 vs USD 9.50 per 1,000 tasks).
- One line: "The gap (−3.1 points) is within noise: its 95% interval is −9.3 to +3.1."
- Bottom line: "Sending everything to the strongest model is the default today. It is also the most
  expensive choice."

**Visual:** two bars (pass rate) with the price written above each bar.

**Say:** "We ran 7 models on 97 coding tasks, including 20 bank-style tickets in English and Hungarian.
The cheapest model nearly matched the most expensive one at one twentieth of the price. That gap is
the opportunity."

## Slide 2. One step: the right model for each request

**Visual:** `routing-flow.png`.

**Say, following the arrows:** "A request enters the gateway. Identity is checked and one strict data
rule set masks secrets and personal data. The router reads the request and predicts its difficulty
class with probabilities. The registry picks the cheapest model allowed for that class, in Azure AI
Foundry or on OTP's own servers. Every decision is logged. One step, no retries, no second call."

## Slide 3. The quality dial τ: the bank decides the trade-off (innovation)

**On the slide**
- Router output example: light 0.72 · medium 0.21 · heavy 0.07.
- Rule: "Use the smallest class whose probability of being enough reaches τ."
- A slider graphic: τ low = cheaper, τ high = safer.
- Three points: classes, not model names (models change, classes stay); calibrated probabilities (a
  0.7 means 7 in 10); τ recalibrated on OTP's own data.

**Say:** "Other routers give you three fixed modes or keyword rules. We give the bank one number it
controls and can audit. Risk sets τ, not us."

## Slide 4. OTP's models plug in by configuration (scalability)

**On the slide:** the registry as a small table:

| Class | Allowed models (example) | Picked |
|---|---|---|
| Light | GPT-5.6 Luna, local 27B | cheapest |
| Medium | GPT-5.6 Terra, GPT-6.1 Sol, local 180B | cheapest |
| Heavy | GPT-5.6 Sol, GPT-6.1 Sol, local 320B | cheapest |

- Callout: "At Azure's public EU prices, GPT-6.1 Sol is cheaper than GPT-5.6 Terra. The registry
  noticed; nobody had to."
- `registry.otp.yaml` already lists all 7 OTP models. OTP's negotiated prices go in one file.

**Say:** "A new model is a line of configuration, not a release."

## Slide 5. What is new

Use the comparison table from `CONTENT_PACK.md` slide 5, shortened to four rows: what it decides,
quality control, trained on the bank's tasks, what is logged. Headline:

**"Foundry and LiteLLM route by general rules. We route by what worked on the bank's own tasks, and we
run inside LiteLLM rather than against it."**

Facts you can state (Microsoft Learn, 18 Nov 2026): Foundry's router has three modes (Balanced,
Quality, Cost), routes among the 45 models in its pool, returns the model it chose, and charges a
routing fee per 1M input tokens. LiteLLM's complexity router uses keyword and length rules or a bundled
model trained on public data.

## Slide 6. Pilot: real code, real tests, honest numbers

**On the slide**
- "97 tasks · 7 models · 679 graded answers · every answer run against tests in an isolated sandbox"
  (97 × 7 = 679).
- The per-suite table (5 suites × 7 models) with the best per row highlighted. Message: **no single
  model wins everywhere**: the best model on BigCodeBench-Hard is the cheap Qwen3 Coder 30B; Sonnet 4.6
  wins the bank tickets.
- Small box: "Upper bound: the best of the 7 models per task would pass 87.6% at USD 0.75 per 1,000
  tasks, cheaper than any single strong model."

**Say:** "This is the room a router can win: higher quality than any single model, at a lower cost.
Our first router, trained on 97 tasks, did not yet beat our own baseline, and our harness told us so.
That is the point of building the harness first."

Do not show router v0 numbers on the slide. Keep them for questions.

## Slide 7. Business case: what OTP could save

**On the slide:** the sensitivity table, labelled "to be measured on OTP's models":

| GPT-5.6 Luna handles | Saved vs always GPT-6.1 Sol |
|---|---|
| 50% of requests | 45% |
| 65% | 58% |
| 75% | 67% |

- One line in euros: "1,000 developers on agentic coding tools (300 requests a day): EUR 586k to
  879k saved per year." (Chat-style use, 20 a day: EUR 39k to 59k.)
- Footnote: "Azure public EU list prices, 4,000 input and 800 output tokens per request. Local models
  not priced."

**Say:** "In our pilot the cheap model was enough for 77% of tasks. We don't carry that number over to
OTP's models, so we show the range. The final measures the real share on OTP's data."

## Slide 8. Ready for OTP: one step away (feasibility)

**On the slide:** a status table. This is the slide that shows you are close.

| Piece | Status |
|---|---|
| Governance gateway: identity, data masking, signed audit log, traces | Running (live demo server) |
| Model registry with OTP's 7 models | Built, tested |
| Evaluation harness: sandbox, 5 task suites, cost, confidence intervals | Built, used for the pilot |
| Router v0 with τ, cross-validation, leave-one-suite-out | Built, measured |
| LiteLLM plugin: our router inside OTP's existing LiteLLM | Built, tested with LiteLLM 1.109.1 |
| Shadow mode: decide and log, traffic unchanged | Built |
| Azure AI Foundry with API key and Entra ID | In progress (needs an Azure resource) |
| OTP data adapter, `make otp-run` | Planned, before the final |

**Say:** "Two ways in: as a plugin in your LiteLLM, or with our full gateway. Either way, shadow mode
first, so nothing changes for developers until OTP switches it on."

## Slide 9. How we will prove it at the final

- Data: bug fixes, refactors and features first (bank tickets, about 30 new multi-file tickets,
  HumanEvalFix, CanItEdit).
- Labelling run from 7 December, three answers per task.
- Baselines: always cheapest, always strongest, LiteLLM's complexity router, Foundry's router once
  Azure access exists.
- Metrics: routing accuracy, macro-F1, calibration, cost saved, quality kept. Tasks no model solves are
  reported apart.
- Generalisation: leave-one-suite-out (tested on kinds of tasks it never saw).
- At the final: τ recalibrated on OTP's models and data.

**Say:** "We set the bar before we see the results. If the router does not beat the baselines, the
report says so."

## Slide 10. Roadmap to 21 January and team Parity AI

| When | What |
|---|---|
| 7 to 20 Dec | Labelling run, new tickets, router v1 |
| 21 Dec to 10 Jan | Azure AI Foundry and Entra ID, data adapter, plugin in a live proxy, rehearsal |
| 10 to 20 Jan | Console routing pages, documentation, freeze |
| 21 Jan | `make otp-run` on OTP's data with OTP's models |

Add team names and roles. Close with the one sentence from the top.

---

## Demo (if you get 60 to 90 seconds or a video)

Show only what runs today:
1. The gateway masking a card number or IBAN in a prompt, and the audit entry it writes (main branch,
   live server).
2. The pilot report: the per-suite table and the confidence intervals.
3. The plugin test: the same request at τ 0.5 goes to the light tier, at τ above 1 to the heavy tier.

Do not show: a console routing page (not built yet), live Azure calls (not run yet). The live server
runs `main`; routing is on `feature/routing`.

## Questions the jury will likely ask

**"Your router did not beat 'always medium'. Why should we believe it will?"**
Because only 9 of 84 solvable pilot tasks needed more than the cheapest model. There was almost nothing
to route. The labelling run adds bug-fix and refactor tasks where the models differ, as the bank
tickets already show (gpt-oss-20b 85%, Sonnet 4.6 95%). And the harness that told us v0 is not ready
is the same one that will tell OTP whether v1 is.

**"Why not just use Foundry's model router?"**
It routes only among the models in its pool, and that pool lists cloud providers (OpenAI, Anthropic,
Microsoft AI, xAI, DeepSeek, Meta, Fireworks), not OTP's local 27B, 180B and 320B models; it is not trained on the bank's tasks; it has three fixed modes; and it adds a routing fee.
We will run it as a baseline once we have Azure access.

**"How do labels from your models carry over to OTP's models?"**
They don't automatically, and we don't assume it. The class is "smallest price step that solves it".
At the final we relabel on OTP's models and recalibrate τ on OTP's data.

**"What happens if the router is wrong or down?"**
A fault or timeout sends the request to the strongest tier, never a weaker one. In shadow mode nothing
changes for users at all.

**"Is our data safe?"**
Masking happens in the gateway before any model sees the prompt. In the evaluation, the code the
models write runs in a sandbox with no network access.

**"How much does the router cost to run?"**
It is a small model in plain Python with no extra model call per request.

**"How fast can you run on our dataset at the final?"**
The adapter maps OTP's dataset format to our task format; `make otp-run` produces the full report. We
rehearse it on a mock template before the final.

## Rules for the deck

- Every number on a slide must be in `CONTENT_PACK.md`.
- Say "pilot, preliminary" next to pilot numbers, and "to be measured on OTP's models" next to savings.
- Never present router v0 as a result, the 87.6% as a strategy, or Azure as live.
- One message per slide; the title is the message.
