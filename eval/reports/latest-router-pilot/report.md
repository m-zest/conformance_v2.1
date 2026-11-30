# Router v0 on the pilot run

Trained and evaluated on 84 labelled tasks from `20261129T205646Z-pilot` (1 sample(s) per task and model), with no new model calls. Labels: the smallest ladder step that solves the task. Ladder: small `cand-gpt-oss-20b`, medium `cand-gpt-oss-120b`, large `cand-sonnet-4-6`.

Left out: 13 tasks that no ladder step solves (bigcodebench_hard 9, humaneval_plus 2, livecodebench 2); 8 of them no model in the run solves. Every ladder strategy fails them, so they say nothing about which step a task needs. All tables below cover the remaining tasks; the perfect router therefore passes 100% of them.

Labels: large 3, medium 6, small 75. Task types: bug_fix 4, contest 18, feature 14, function 46, refactor 2.

## Verdict

**Not meaningful yet**: at least one check fails. Do not present these numbers as router performance.

| Check | Result |
|---|---|
| Accuracy interval above always-small | fail |
| Macro-F1 interval above always-small | fail |
| Beats the majority class on most held-out suites | fail |
| Stable across cross-validation repeats (spread 0.10 <= 0.10) | pass |

## Classification (out-of-fold, repeated 5-fold cross-validation)

| Metric | Router | Always small |
|---|---|---|
| Accuracy (95% CI) | 81.0% (72.6% to 89.3%) | 89.3% |
| Macro-F1 (95% CI) | 0.51 (0.30 to 0.68) | 0.31 |
| Macro ROC-AUC | 0.63 | 0.50 |
| Brier score (lower is better) | 0.265 | |
| Expected calibration error | 0.101 | |

Accuracy over the 20 cross-validation repeats: 0.76 to 0.86. A random guess with the class shares: 80.4%.

Confusion (rows: true class, columns: predicted; small, medium, large):

```
  small    65     7     3
 medium     5     1     0
  large     1     0     2
```

## Routing outcome by tau (the quality dial)

Pass rate and cost from the run's measured answers. Tau is chosen here on the same tasks, so the best row is optimistic.

| Strategy | Pass rate | Cost per 1,000 requests | Mix (small/medium/large) |
|---|---|---|---|
| always large | 92.9% | $6.356 | 0/0/84 |
| always medium | 94.0% | $0.726 | 0/84/0 |
| always small | 89.3% | $0.418 | 84/0/0 |
| perfect router | 100.0% | $0.618 | 75/6/3 |
| router, tau 0.5 | 94.0% | $0.770 | 69/10/5 |
| router, tau 0.6 | 94.0% | $0.857 | 67/11/6 |
| router, tau 0.7 | 94.0% | $0.958 | 62/14/8 |
| router, tau 0.8 | 91.7% | $1.163 | 56/17/11 |
| router, tau 0.85 | 91.7% | $1.365 | 38/33/13 |
| router, tau 0.9 | 90.5% | $2.220 | 29/39/16 |
| router, tau 0.95 | 92.9% | $2.516 | 23/36/25 |

## Baseline: LiteLLM complexity_router

LiteLLM 1.109.1, `auto_router/complexity_router`, default settings, local classifiers only (no model calls), on the same tasks. Its tiers map to the ladder as SIMPLE to small, MEDIUM to medium, COMPLEX and REASONING to large. Not trained on these tasks, so no cross-validation is needed.

| Classifier | Accuracy | Macro-F1 | Pass rate | Cost per 1,000 requests | Mix (small/medium/large) |
|---|---|---|---|---|---|
| heuristic | 10.7% | 0.08 | 94.0% | $1.366 | 5/73/6 |
| heuristic_v2 | 50.0% | 0.26 | 91.7% | $0.641 | 44/40/0 |

## Leave one suite out (tau 0.7)

The router is trained without a suite and tested on it: how it does on a kind of task it has not seen.

| Held-out suite | n | Accuracy | Majority class (train) | Its accuracy | Router pass / cost | Always large pass / cost |
|---|---|---|---|---|---|---|
| bigcodebench_hard | 10 | 60.0% | small | 60.0% | 80.0% / $0.652 | 70.0% / $7.086 |
| humaneval_plus | 18 | 100.0% | small | 100.0% | 100.0% / $0.208 | 94.4% / $3.623 |
| livecodebench | 18 | 83.3% | small | 94.4% | 94.4% / $1.001 | 94.4% / $12.858 |
| mbpp_plus | 18 | 94.4% | small | 94.4% | 94.4% / $0.142 | 100.0% / $1.205 |
| tickets | 20 | 80.0% | small | 85.0% | 85.0% / $0.469 | 95.0% / $7.237 |

## Limits

- One sample per task and model in the pilot: a label can flip with another sample.
- The label is defined on this ladder. At another organisation the classes map to its models through the model registry, and tau is recalibrated on its data; how well the classes carry over is measured there.
- Features come from the request text only, so the router can be applied to unseen data, but a small training set limits what it can learn.
