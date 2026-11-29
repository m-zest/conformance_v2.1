# Pilot findings

Checks made on the pilot (100 tasks, 7 models, Amazon Bedrock EU, one sample each) before any of its numbers go into the Round 2 deck. Every number here comes from `eval/reports/`; the evidence for each failed answer is in `inspection-cand-sonnet-4-6.md` next to the report.

## 1. Why the large model scored below gpt-oss-120b

Claude Sonnet 4.6 failed 23 of the 100 tasks in the first report. For each one, `make eval-inspect RUN=pilot` shows the raw answer, the code the grader ran, the grader's message, the failing input or the tests, and whether the reference solution passes in the sandbox today. Each failure was read and classified:

| Class | Tasks | What happened |
|---|---|---|
| Model error | 18 | Wrong logic or a detail the tests require. HumanEval-91 (counts a lone "I" as a sentence), HumanEval-158 (wrong tie-break: "abcc" before "abc"), HumanEval-76 (floating-point logarithm on very large integers), LiveCodeBench arc194_b and arc194_c (wrong answers), BigCodeBench 582 (fixed 30 bins where the tests expect automatic bins), 445 (rejects 3 points), 310 (rounds the averages), 763 (CSV column named `field` instead of `key`), 37 (sorted the wrong way), 567, 592, 124, 723, 82, 341, 211 (no model passes these), bank ticket payment-validate in Hungarian (accepts the number 100 where the prompt asks for a string) |
| Benchmark defect | 2 | MBPP+ 459 and 806: the official answer contradicts the task text (for "Aaa" it says the longest run of capitals is 0). Sonnet's answers are correct. No model can pass them |
| Flaky test | 1 | BigCodeBench-1040: graded twice on the same code, its socket-timing tests pass once and fail once, for every model |
| Output limit | 1 | LiveCodeBench abc389_f: Sonnet reasoned in plain text until the 16,000-token limit and never finished the code. The limit is the same for every model |
| Extraction error (fixed) | 1 | Bank ticket payment-validate in English: Sonnet wrote `from date import date`, then "Wait, I have an import error. Let me fix:" and a corrected second code block. The grader took the longer first block. It now takes the last block that defines the requested function. 27 answers from five models had several code blocks and were graded again; Sonnet's corrected answer passes |
| Sandbox problem | 0 now | Two contest answers used `sortedcontainers`, which contest judges provide; the sandbox lacked it. Fixed in sandbox version 2, and every answer was graded again |

After the fixes Sonnet 4.6 fails 19 of the 97 remaining tasks: 18 model errors and the output limit. So, apart from the one extraction bug, the score is not a grading artefact: Sonnet 4.6 without extended reasoning makes real mistakes on these tasks, and gpt-oss-120b, which always reasons before answering, makes fewer on contest problems. The two defects and the flaky test are now listed under `defects` in `eval/config/eval.yaml` and dropped from every report, with the reason printed in the report.

### Timeouts on a busy server

Every answer that timed out was graded again, twice, on a quiet sandbox. One of seven (LiveCodeBench 3776, Qwen3 235B) passed both times: on the server, where the sandbox runs three gradings at once on four cores, it had run out of time. The harness now grades every timed-out answer once more at the end of the run, alone, before the timeout counts (grading version 2). The grade key now also holds the digest of the code the grader runs, so a change to code extraction regrades only the answers it affects. The other six are slow solutions.

### The 14 tasks no ladder step passes

| Task | Passed by another model | Reference |
|---|---|---|
| HumanEval-91, HumanEval-76 | Devstral 2 and Haiku 4.5; Qwen3 235B | passes |
| MBPP+ 459, 806 | none | benchmark defect (above) |
| LiveCodeBench abc389_f, arc194_c | Qwen3 235B and Haiku 4.5; none | LiveCodeBench publishes tests only, no reference |
| BigCodeBench 567, 592, 124, 723, 82, 341, 211 | none | passes |
| payment-validate (Hungarian) | gpt-oss-20b, Qwen3 235B | passes |

Every reference that exists passes in the sandbox, so these are hard tasks, not broken ones, apart from the two MBPP+ defects. "No ladder step" means none of Qwen3 Coder 30B, gpt-oss-120b and Sonnet 4.6; four of the 14 are solved by another candidate.

## 2. The models that were run

| Group | Model ID on Bedrock | Region |
|---|---|---|
| cand-qwen3-coder-30b (small) | `qwen.qwen3-coder-30b-a3b-v1:0` | eu-central-1 |
| cand-gpt-oss-20b | `openai.gpt-oss-20b-1:0`, reasoning effort medium | eu-central-1 |
| cand-gpt-oss-120b (medium) | `openai.gpt-oss-120b-1:0`, reasoning effort medium | eu-central-1 |
| cand-qwen3-235b | `qwen.qwen3-235b-a22b-2507-v1:0` | eu-central-1 |
| cand-devstral-2 | `mistral.devstral-2-123b` | eu-central-1 |
| cand-haiku-4-5 | `eu.anthropic.claude-haiku-4-5-20251001-v1:0` | EU inference profile, called in eu-central-1 |
| cand-sonnet-4-6 (large) | `eu.anthropic.claude-sonnet-4-6` | EU inference profile, called in eu-central-1 |

Haiku 4.5 is in every table of the report as `haiku-4-5`.

**Why Sonnet 4.6 and Haiku 4.5, not 5.5.** The plan named Claude Sonnet 5.5 and Haiku 5.5, called through the EU inference profiles `eu.anthropic.claude-sonnet-5-5` and `eu.anthropic.claude-haiku-5-5`. When `make eval-check` first ran on the server, Bedrock refused them ("anthropic.claude-haiku-5-5 is not available for this account"). To keep every call in the EU, the candidates were changed to Sonnet 4.6 and Haiku 4.5 (commit e69fced). No configuration fell back silently: LiteLLM fallbacks are disabled for evaluation calls, and the harness checks that every answer came from the model group it asked for.

On 29 November, `./scripts/bedrock-models.sh` on the server listed both 5.5 models and their `eu.` inference profiles as active in eu-central-1 for this account. A listing does not prove the account may call them, so `cand-sonnet-5-5`, `cand-sonnet-5-5-high` and `cand-haiku-5-5` are in `deploy/litellm/config.bedrock.yaml` again, and `make eval-check` sends each one a short request. If they answer, they become candidates and are labelled from the same cache, without repeating the other models.

## 3. The honest comparison

The jury's baseline is "always the strongest model". On these tasks the large step, Sonnet 4.6, is not stronger than gpt-oss-120b, so the report now shows both baselines side by side, and the ceiling against each.

Pilot after the fixes: 97 tasks (100 minus 2 benchmark defects and 1 flaky test), 7 models, one sample each, report `eval/reports/20261129T205646Z-pilot/`.

| Strategy | Pass@1 (95% CI) | Cost per 1,000 tasks | vs always large | vs always medium |
|---|---|---|---|---|
| always large: Claude Sonnet 4.6 | 80.4% (72.2% to 87.6%) | $9.50 | baseline | -1.0 pts (-7.2 to +5.2) |
| always medium: gpt-oss-120b | 81.4% (73.2% to 88.7%) | $0.76 | +1.0 pts (-5.2 to +7.2), cost -92% | baseline |
| perfect router (ceiling) | 87.6% (80.4% to 93.8%) | $0.75 | +7.2 pts (+2.1 to +12.4), cost -92% | +6.2 pts (+2.1 to +11.3), cost -1% |

What this says, and what it does not:

- **Always-large against always-medium:** on these 97 tasks the two are level (the interval of the difference contains 0), and medium costs 92% less. Sonnet 4.6 at default effort is not clearly the strongest model here.
- **Why not always use gpt-oss-120b?** Because neither model solves everything, and they fail on different tasks. A router that picks per task has headroom above both: the ceiling is 6.2 points above always-medium at the same cost, and that difference is established (its interval excludes 0). The trained router (phase 4) aims to recover part of that headroom; the ceiling is not a result.
- **Where routing matters:** contest problems (small 40%, medium 90%, large 85%) and the bank tickets (small 50%, medium 85%, large 95%). On HumanEval+, MBPP+ and BigCodeBench-Hard the steps barely differ.
- **The strongest model for the baseline:** the full run adds Sonnet 4.6 at high effort on the tasks no candidate solves. If it, or a Sonnet 5.5 the account is offered, is clearly stronger, the required "always strongest" baseline moves to it.

Safe wording for the deck:

> Preliminary pilot (97 tasks, 7 models on Amazon Bedrock EU, one sample each): the models differ strongly on contest problems and bank tasks, not on easy benchmarks. On bank tasks the small model passes 50%, the medium and large ones 85 to 95%. A perfect router would reach 87.6% at $0.75 per 1,000 tasks, against 80.4% at $9.50 for always using Claude Sonnet 4.6, and 81.4% at $0.76 for always using gpt-oss-120b. The trained router (next phase) aims to close part of this gap.

## 4. Full run

| Suite | Tasks | Why |
|---|---|---|
| LiveCodeBench (since 2025) | every usable problem (175) | separates the models most: small 40%, medium 90% |
| Bank tickets, EN and HU | all 92 | the OTP-like work; small 50%, medium and large 85 to 90% |
| HumanEval+, MBPP+, BigCodeBench-Hard | 40 each | so the router also learns which tasks are easy |

Three samples per task and model, the same seven candidates, then Sonnet 4.6 at high effort only on the tasks no candidate passes. Cost from the per-call costs measured in the pilot: about 27 USD for the seven candidates (61% of it Sonnet) and about 3 USD for the escalation, about 31 USD in total. The run prints its own estimate and asks before it starts; set the cap above it, for example `EVAL_MAX_USD=45`.
