# Evaluation

How Conformance Router is measured: which tasks, which models, how answers are graded, how the labels and baselines are computed, and how anyone can reproduce a report. The design is in [ROUTING.md](ROUTING.md). Every number in the documentation, the console and the README comes from a report produced by this procedure and stored in `eval/reports/`.

Status: the harness is built and tested (phase 3). No run against real models has been made yet, so there are no results here.

## 1. What is measured

For every task and every candidate model: does the model's answer pass the task's unit tests, what did it cost, how long did it take. From that:

- a **label** per task: the cheapest step of the size ladder (light, medium, heavy) that solves it;
- the **pass rate and cost of every strategy**: always using one model, the oracle (perfect labels), random routing, simple rules, and from phase 4 the router;
- **quality retained and cost saved** against always using the heavy model.

## 2. Tasks

| Suite | Source | Selected | Pilot | Graded by |
|---|---|---|---|---|
| `humaneval_plus` | EvalPlus HumanEval+ v0.1.10 | 50 of 164 | 20 | Reference and answer run on every base and extra input; outputs compared with EvalPlus's tolerances and special cases |
| `mbpp_plus` | EvalPlus MBPP+ v0.2.0 | 50 of 378 | 20 | Same as above |
| `livecodebench` | LiveCodeBench `code_generation_lite`, problems published from 2025-01-01 | 80 | 20 | Public and hidden tests: standard input and output, or calls to `Solution().<method>` |
| `bigcodebench_hard` | BigCodeBench-Hard v0.1.4 (instruct) | 120 of 148 | 20 | The task's unittest test cases |
| `tickets` | Bank tickets written for this project, `eval/datasets/tickets/` | all 92 | 20 | The ticket's tests |

Selection is deterministic: tasks are ordered by a hash of the seed and their group, and a suite contributes the first n. The pilot is therefore always a subset of the full run, and its answers are reused.

**Pinned data.** The first download of each benchmark file records its SHA-256 in `eval/datasets/lock.json`, which is committed. Every later run verifies the file against it. A file can also be put in `eval/datasets/raw/` by hand.

**Self-check.** Before any model is called, every reference solution is graded in the sandbox (`eval/datasets/selfcheck.json`). A task whose reference fails is excluded and listed in the report. For bug-fix tickets the unchanged starter code must fail, which proves the tests catch the bug. LiveCodeBench has no reference solutions; its tasks are checked for having tests.

### 2.1 Bank tickets

46 tickets of the kind a bank's developers bring to a coding assistant, each with a prompt in English and in Hungarian, so 92 tasks. Both language versions of a ticket always fall in the same split.

| Category | Examples |
|---|---|
| Validation | Hungarian IBAN with both domestic check digits, IBAN from an account number, BIC, Luhn, TAJ number, personal tax ID |
| Money | Cash rounding to 5 forints, annuity schedule, day count conventions, tariff fees, bill splitting without losing a fillér |
| Parsing and formatting | Forint amounts as Hungarians write them, statement CSV export, phone numbers, account numbers |
| Concurrency | Race condition in transfers, deadlock between opposite transfers, concurrent screening calls with limits and timeouts |
| Security | SQL injection, path traversal, unpickling client data, reset tokens, password hashing, PII in logs, tamper-evident audit log |
| Algorithms and APIs | Reconciliation, card hold peaks, FX arbitrage, interbank netting, velocity checks, idempotent payments, rate limiting, retries |
| Bug fixes and refactoring | Pagination, a None crash in a report, float money, a refactor that must keep behaviour identical |
| SQL (SQLite) | Monthly turnover, running balance, top spenders, dormant accounts, duplicate card payments, a migration |

Difficulty is set per ticket (easy, medium, hard). The tests check behaviour, not wording: concurrency tickets run many threads; security tickets send attack inputs; the refactoring ticket compares the new code with the old on every combination of inputs.

## 3. Candidates and the ladder

Every candidate in `eval/config/eval.yaml` answers every task. A candidate is a LiteLLM model group, one per model and effort level. With `deploy/litellm/config.bedrock.yaml` they are:

| Group | Model on Amazon Bedrock (EU) |
|---|---|
| `cand-qwen3-coder-30b` | Qwen3-Coder 30B A3B |
| `cand-gpt-oss-20b`, `cand-gpt-oss-120b` | gpt-oss 20b and 120b |
| `cand-qwen3-235b` | Qwen3 235B A22B 2507 |
| `cand-devstral-2` | Devstral 2 123B |
| `cand-haiku-4-5` | Claude Haiku 4.5 |
| `cand-sonnet-4-6`, `cand-sonnet-4-6-high` | Claude Sonnet 4.6, default and high effort |

The Claude 5.5 models are listed in eu-central-1 (`./scripts/bedrock-models.sh`), but AWS refuses them for this account ("not available for this account ... contact AWS Sales"), in the API and in the console. The newest Claude models the account can call are Sonnet 4.6 and Haiku 4.5, through the `eu.` inference profiles. Anthropic models need the one-time first-use form in the Bedrock console.

The **ladder** names the light, medium and heavy steps the labels are computed against. It was Qwen3-Coder 30B, gpt-oss-120b and Sonnet 4.6 for the pilot, and is now ordered by price: gpt-oss-20b (the cheapest candidate), gpt-oss-120b and Sonnet 4.6. Because every candidate is measured, the router study (`make eval-router`) recomputes the labels for the configured ladder from the run's sandbox-graded pass rates, without new model calls or regrading. Tasks no ladder step solves are left out of the router study and reported separately.

Prices are read from the same LiteLLM file the gateway uses. The report shows for each price whether it has been confirmed on the provider's page.

## 4. Labelling

- **Samples.** Each candidate answers each task 3 times in the full run, once in the pilot.
- **Sampling.** Every model runs with its provider's default sampling, the setting the gateway uses in production and the setting the heavy tiers run with. The difference between samples is part of what is measured: a pass rate of 2 of 3 is a different fact from 3 of 3.
- **Pass.** A candidate passes a task when at least 2 of its 3 samples pass all tests.
- **Label.** The cheapest ladder step that passes, or `none` when no step does.
- **Prompt.** One system prompt for every model (answer with one fenced code block) and the task's prompt. The code is taken from the block that defines the expected function or class.
- **Fallbacks off.** Requests go to LiteLLM with fallbacks disabled. The group and model that answered are read from LiteLLM's response headers; an answer from any other model is excluded and counted in the report.
- **Errors.** Rate limits and outages are retried with backoff. An answer that still fails is not counted, and is asked for again on the next run.
- **Tokens.** Input, output and reasoning tokens are stored separately. Cost uses input and output tokens; reasoning and thinking tokens are part of the output tokens.

### 4.1 Grading in the sandbox

Answers are run only in the `sandbox` service: an internal network with no route to the internet, a read-only file system, no capabilities, a non-root user, and for every run its own temporary directory, CPU, memory, process and file size limits, a wall-clock timeout that kills the whole process group, and capped output. The grader records the result, the first failure type (syntax error, missing function, wrong answer, timeout and others) and how many tests passed.

Python answers are also scanned with Bandit. **SecurePass@1** counts an answer only if it passes its tests and has no high-severity or high-confidence medium-severity finding.

### 4.2 Cache

Every answer is stored in `eval/cache/responses/` under a key derived from the task, the group, the provider model behind it, the parameters, the prompt and the sample number. Grades are stored in `eval/cache/grades/` under a key derived from the answer, the grader and the tests. A run asks only for what is missing, so an interrupted run resumes, and a finished run costs nothing to repeat. At the end of a run the cache is packed into sorted, deterministic `.jsonl.gz` files, which are committed.

### 4.3 No secrets in the cache

`make eval-check-cache` runs automatically at the end of every run and fails it if:

1. a record has a field named like a credential or an HTTP auth header;
2. any value contains a secret the evaluation knows (the LiteLLM key, provider and AWS keys, the sandbox token, a gateway key);
3. any value looks like a credential (provider keys, gateway keys, AWS access keys, bearer tokens, JWTs).

Requests are never stored with their headers, so rules 1 and 2 cannot be triggered by normal use. Rule 3 can be triggered by a model that writes an example key into an answer: a person reviews the finding, and if it is not a real credential, adds its fingerprint to `eval/cache/secrets-allowlist.json`.

## 5. Splits

Each stratum (suite and difficulty) is divided into training (50%), calibration (25%) and a locked test set (25%) by a seeded hash of the task group. The training split is used to tune rules and train the router, the calibration split to set its threshold, and the test split only for the final numbers. The split of every task is in the report's `tasks.json`.

## 6. Strategies and metrics

| Strategy | What it does |
|---|---|
| always *candidate* | One model for every task. `always` heavy is the baseline |
| perfect router (ceiling) | For each task, the cheapest ladder step with the best pass rate, chosen with the test results. The upper bound for any router, not a result |
| random | The oracle's tier mix, assigned at random. Scored by its expectation, so it has no sampling noise |
| prompt length rule | Short prompts to light, long to heavy; thresholds tuned on the training split |
| keyword rule | Hard markers (concurrency, security, migration and similar, in English and Hungarian) to heavy, easy markers to light, the rest to medium |
| router, router with cascade | Phases 4 and 5 |

The report opens the comparison with a **headline table**: always-heavy (the required baseline), always-medium, the best single model if it is neither (chosen after the fact, so flagged as such), and the ceiling, each with its difference to always-heavy and to always-medium and a 95% paired bootstrap interval. The comparison against always-medium answers the question "why not always use the medium model?".

For each strategy: Pass@1 and SecurePass@1 with 95% bootstrap intervals over tasks, cost per task and per 1,000 tasks, output tokens, p50 and p95 latency, quality retained and cost saved against always-heavy with a paired interval, and for strategies that choose one ladder step per task, routing accuracy, macro-F1 and the confusion matrix against the labels. ROC-AUC and calibration (Brier score, ECE) apply to the router's probabilities and are added in phase 4.

**How much a run can prove.** A pass rate measured on n tasks has a sampling error. With 0 failures in 30 tasks, the exact one-sided 95% upper bound on the failure rate is still 9.5% (Clopper-Pearson), so the 30-task pilot can show whether the tiers differ but cannot certify a quality guarantee. That is the job of the calibration split in phase 4.

## 7. Pilot and the decision before the full run

The pilot is kept cheap on purpose (`pilot` in `eval/config/eval.yaml`):

| Setting | Pilot | Full run |
|---|---|---|
| Tasks per suite | 20 (10 bank tickets in both languages) | every usable LiveCodeBench problem and bank ticket; 40 each of HumanEval+, MBPP+ and BigCodeBench-Hard |
| Samples per task | 1 | 3 |
| Candidates | Qwen3-Coder 30B, gpt-oss-20b, gpt-oss-120b, Qwen3 235B, Devstral 2, Haiku 4.5, Sonnet 4.6 | the same seven |
| Escalation | none | Sonnet 4.6 at high effort, only on the tasks no candidate passes |
| Ladder | Qwen3-Coder 30B, gpt-oss-120b, Sonnet 4.6 | set from the pilot |

The pilot's answers are reused by the full run: the cache key of a sample does not depend on how many samples a run asks for.

With one sample, the pilot shows whether the tiers separate; it cannot show how stable a model's answers are. Its report starts with **tasks passed per suite** for every model (passed / answered), and has a section "Do the tiers differ?" with the pass rate of each ladder step per suite and a note where routing has little to work with:

- the light step passes more than 90% of a suite, or
- the heavy step is less than 10 points better than the light one.

Such a suite gets fewer tasks in the full run, in favour of LiveCodeBench and the bank tickets. The full run starts only after the pilot report has been reviewed. Pilot numbers are preliminary: they come from 20 tasks per suite and one sample.

The full run puts its tasks where the pilot found the models differ: contest problems (light step 40%, medium 90%) and bank tickets (50% against 85 to 90%). HumanEval+, MBPP+ and BigCodeBench-Hard keep 40 tasks each, so the router also learns which tasks are easy.

**Escalation.** After the seven candidates, `escalation` in `eval/config/eval.yaml` (Sonnet 4.6 at high effort) is tried only on the tasks that none of them passes. It is not part of the ladder; the report has a section saying how many of those tasks it solves and at what cost. The cost estimate counts it at `expected_share` of the tasks.

### 7.1 Failed answers and benchmark defects

`make eval-inspect RUN=pilot` (or `GROUP=cand-...` for another model) writes `inspection-<group>.md` next to the report: for every task the model failed, which other models passed it, the finish reason and output tokens, the grader's verdict and message, the failing input, the code the grader ran, the raw answer and the tests, plus a check that the reference solution passes in the sandbox today. It calls no model.

Tasks whose official answer contradicts the task text, or whose tests pass and fail on the same code, are listed under `defects` in `eval/config/eval.yaml`, with the reason, and dropped after selection (so the selection and the cache do not change). Every report lists them. A task is added there only with the evidence from an inspection file.

### 7.2 Spending controls

- **Estimate and confirmation.** Before any paid call, the run prints, per model, the new calls, the calls already in the cache, and the estimated cost in USD: the prompt's size in tokens (about 3.5 characters per token, on the high side) times the input price, plus an assumed number of output tokens times the output price (2,000 per call; 3,000 for gpt-oss, which always reasons; 6,000 for high-effort groups). It then asks for confirmation. `YES=1` skips the question.
- **Hard cap.** `EVAL_MAX_USD` (default 10) is checked before every call: a call is made only if the cost so far (actual for finished calls, estimated for calls in progress) plus its own estimate stays under the cap. When the cap is reached the run makes no more calls, writes the report for what was answered, and says so at the top of the report.
- **Actual spend.** The run prints its actual spend, computed from the token counts the models returned and the prices in the tier file, and the report records it.

## 7.3 OTP's format: scope labels, judge baseline, costs and `make otp-run`

OTP labels every task **light, medium or heavy** by scope (light: a small bug fix or edit; heavy: a
library MVP, a major refactor, a rewrite in another language) and measures routing accuracy against
those labels, per level. Task descriptions are English. Cost is every token, reasoning included, at
public Azure AI Foundry prices.

- **Scope label** (`conformance_eval/scope.py`). The same definition applied to every task, from the
  size of the work in its reference solution: lines changed for an edit, solution lines and top-level
  definitions for new code, files touched. Thresholds are in the module and in every report. Tasks
  without a reference (LiveCodeBench) use the shortest answer that passed, or stay unlabelled. Every
  labelling run's `tasks.json` carries `label_success` (cheapest ladder step that solved it) and
  `label_scope` side by side.
- **Router on the scope label** (`make eval-router`, report `reports/latest-router-scope/`). Primary
  target. The headline metric is **leave-one-source-out** (trained without a source, tested on it,
  pooled); cross-validation within sources is shown only as an optimistic reference. Sources: the
  benchmark suites, SWE-bench issues labelled by the size of the real fix (description only, MIT
  licence), and 40 hand-written heavy tasks (`router/corpus.py`). The report also shows which features
  identify the source and the router with and without them. English is the main set; the
  Hungarian tickets are an extra test. Accuracy, macro-F1, ROC-AUC, calibration, precision and recall
  per class; baselines: majority class, LiteLLM complexity_router, LLM judge. Also: agreement of the
  scope label with the model-success label and with the ticket authors' difficulty (Cohen's kappa).
  The router reads the task text only, not the harness's system prompt.
- **LLM-as-judge baseline** (`make eval-judge`). A cheap model labels each task zero-shot from a
  rubric written from OTP's definitions. `make eval-judge` prints the cost from measured characters
  per token and makes no call; `make eval-judge-run GROUP=... YES=1` runs it under the spending cap.
  The router study picks up its verdicts.
- **Costs.** Reasoning tokens are output tokens: every cost is input tokens × input price + output
  tokens × output price, where output is the larger of the completion tokens and the reasoning tokens
  a provider reports (`prices.billed_output_tokens`, the gateway's `billed_output_tokens`). The OTP
  registry (`deploy/registry/registry.otp.yaml`) carries public Azure AI Foundry prices (EUR, Data Zone
  EU); the local 27B, 180B and 320B models are priced as the Foundry model with the closest parameter
  count (Codestral, gpt-oss-120b, Llama 4 Maverick), a stated assumption. Pilot reports still use the
  Bedrock prices of the models that were run.
- **`make otp-run`** reads OTP's file through a mapping (`config/otp.mapping.example.yaml`): id,
  description and the light/medium/heavy label column, with label spellings. It routes every task with
  the scope-trained router, and reports accuracy, macro-F1, ROC-AUC, precision and recall per level,
  the confusion table, and the model each class goes to. No model is called. A mock file built from
  our English tickets (`datasets/otp_mock/`) is used to rehearse it.

## 8. Running it

On the server, after `scripts/setup-routing.sh`:

```bash
make eval-build
```

```bash
make eval-check
```

```bash
make eval-pilot
```

`eval-check` sends one short request to every model group and shows which model answered; fix any group that fails before the pilot. `eval-pilot` downloads and pins the benchmarks, runs the self-check, prints the cost estimate and asks before it calls any model, labels the pilot, writes `eval/reports/latest-pilot/report.md`, and runs the secret check. A different cap: `make eval-pilot EVAL_MAX_USD=5`. Then commit the results:

```bash
git add eval/datasets/lock.json eval/datasets/selfcheck.json eval/cache eval/reports && git commit -m "Evaluation pilot"
```

Other commands: `make eval-inspect RUN=pilot` shows the evidence behind a model's failures (section 7.1), `make eval-report RUN=pilot` rebuilds a report from the cache without calling any model, `make eval-quick` checks the pipeline on the bank tickets, `make eval-test` runs the evaluation's own tests.

## 9. Reproducing a report

Everything a report depends on is in the repository: the pinned benchmark checksums, the self-check results, the packed cache, the evaluation settings, and the tier file with its prices. `make eval-report RUN=full` regrades nothing that is already graded, calls no model, and rebuilds the same tables and charts. Each `results.json` records the configuration digest, the SHA-256 of the tier file, the harness and sandbox versions and the dataset lock, so two reports can be checked for having been made from the same inputs.

Calling the models again does not give identical answers: cloud models are not deterministic, even at the same settings. The cache is what makes the numbers reproducible; the samples per task measure how much answers vary.

## 10. Limits

- EvalPlus's comparison rules and special cases are re-implemented in `eval/conformance_eval/harness/evalplus_main.py`, not taken from the EvalPlus package.
- BigCodeBench tasks that need a library missing from the sandbox, or network access, fail their self-check and are excluded. The report lists them.
- Tasks are in Python and SQL. Java and TypeScript tasks would need their toolchains in the sandbox and are not included yet.
- The Hungarian prompts of the bank tickets were written for this project.
- The sandbox protects against accidents and misbehaving code. It does not defend against code written to forge its own verdict; every verdict can be re-checked from the cached answers.
