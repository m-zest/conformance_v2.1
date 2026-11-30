# Router v0 on the pilot run

Trained and evaluated on 97 labelled tasks from `20261129T205646Z-pilot` (1 sample(s) per task and model), with no new model calls. Labels: the smallest ladder step that solves the task; tasks no step solves count as large. Ladder: small `cand-qwen3-coder-30b`, medium `cand-gpt-oss-120b`, large `cand-sonnet-4-6`.

Labels: large 15, medium 20, small 62. Task types: bug_fix 4, contest 20, feature 14, function 57, refactor 2.

## Verdict

**Not meaningful yet**: at least one check fails. Do not present these numbers as router performance.

| Check | Result |
|---|---|
| Accuracy interval above always-small | fail |
| Macro-F1 interval above always-small | pass |
| Beats the majority class on most held-out suites | fail |
| Stable across cross-validation repeats (spread 0.12 <= 0.10) | fail |

## Classification (out-of-fold, repeated 5-fold cross-validation)

| Metric | Router | Always small |
|---|---|---|
| Accuracy (95% CI) | 60.8% (51.5% to 71.1%) | 63.9% |
| Macro-F1 (95% CI) | 0.51 (0.40 to 0.61) | 0.26 |
| Macro ROC-AUC | 0.71 | 0.50 |
| Brier score (lower is better) | 0.538 | |
| Expected calibration error | 0.217 | |

Accuracy over the 20 cross-validation repeats: 0.53 to 0.65. A random guess with the class shares: 47.5%.

Confusion (rows: true class, columns: predicted; small, medium, large):

```
  small    45     4    13
 medium     8     7     5
  large     7     1     7
```

## Routing outcome by tau (the quality dial)

Pass rate and cost from the run's measured answers. Tau is chosen here on the same tasks, so the best row is optimistic.

| Strategy | Pass rate | Cost per 1,000 requests | Mix (small/medium/large) |
|---|---|---|---|
| always large | 80.4% | $9.505 | 0/0/97 |
| always medium | 81.4% | $0.757 | 0/97/0 |
| always small | 63.9% | $0.417 | 97/0/0 |
| perfect router | 87.6% | $4.659 | 62/20/15 |
| router, tau 0.5 | 75.3% | $2.473 | 53/24/20 |
| router, tau 0.6 | 75.3% | $3.117 | 45/25/27 |
| router, tau 0.7 | 77.3% | $3.703 | 41/25/31 |
| router, tau 0.8 | 79.4% | $6.911 | 32/23/42 |
| router, tau 0.85 | 79.4% | $7.439 | 11/18/68 |
| router, tau 0.9 | 79.4% | $8.657 | 3/10/84 |
| router, tau 0.95 | 79.4% | $8.974 | 1/4/92 |

## Leave one suite out (tau 0.7)

The router is trained without a suite and tested on it: how it does on a kind of task it has not seen.

| Held-out suite | n | Accuracy | Majority class (train) | Its accuracy | Router pass / cost | Always large pass / cost |
|---|---|---|---|---|---|---|
| bigcodebench_hard | 19 | 42.1% | small | 47.4% | 52.6% / $2.303 | 36.8% / $7.929 |
| humaneval_plus | 20 | 90.0% | small | 90.0% | 90.0% / $0.182 | 85.0% / $3.690 |
| livecodebench | 20 | 30.0% | small | 40.0% | 75.0% / $10.091 | 85.0% / $26.555 |
| mbpp_plus | 18 | 94.4% | small | 94.4% | 94.4% / $0.768 | 100.0% / $1.205 |
| tickets | 20 | 55.0% | small | 50.0% | 65.0% / $0.357 | 95.0% / $7.237 |

## Limits

- One sample per task and model in the pilot: a label can flip with another sample.
- The label is defined on this ladder. At another organisation the classes map to its models through the model registry, and tau is recalibrated on its data; how well the classes carry over is measured there.
- Features come from the request text only, so the router can be applied to unseen data, but a small training set limits what it can learn.
