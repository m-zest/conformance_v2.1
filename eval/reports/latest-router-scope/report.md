# Router on the scope-based label (light, medium, heavy)

Primary target: the scope label, as OTP labels its tasks. Trained and evaluated on 755 English tasks; the 46 Hungarian tickets are an extra test. No model calls.

## Scope labels

Rubric (`conformance_eval/scope.py`): an edit is light up to 12 changed lines, medium up to 60, heavy above; new code is light up to 10 lines in one function, medium up to 60, heavy above or with 4 or more top-level functions or classes or 3 or more files. A rewrite in another language is heavy. Lines are code lines without blanks, comments, docstrings and imports. Tasks without a reference solution use the shortest answer that passed; tasks with neither are not labelled.

| Suite | light | medium | heavy | not labelled |
|---|---|---|---|---|
| bigcodebench_hard | 12 | 136 | 0 | 0 |
| humaneval_plus | 144 | 20 | 0 | 0 |
| livecodebench | 3 | 16 | 0 | 156 |
| mbpp_plus | 350 | 28 | 0 | 0 |
| tickets | 36 | 56 | 0 | 0 |

**No task in these sets is heavy by scope.** Heavy precision and recall cannot be measured until heavy tasks (library MVP, major refactor, rewrite in another language) are added.

## Classification against the scope label (English, out-of-fold, repeated 5-fold cross-validation)

| Metric | Router | Always light |
|---|---|---|
| Accuracy (95% CI) | 89.1% (87.0% to 91.4%) | 69.8% |
| Macro-F1 (95% CI) | 0.87 (0.84 to 0.90) | 0.41 |
| Macro ROC-AUC | 0.90 | 0.50 |
| Brier score | 0.195 | |
| Expected calibration error | 0.048 | |

Accuracy over the 20 repeats: 0.88 to 0.89.

| Class | Support | Predicted | Precision | Recall |
|---|---|---|---|---|
| light | 527 | 541 | 91.1% | 93.5% |
| medium | 228 | 214 | 84.1% | 78.9% |
| heavy | 0 | 0 | n/a | n/a |

## Baselines on the same English tasks

| Classifier | n | Accuracy (95% CI) | Macro-F1 | light P / R | medium P / R | heavy P / R |
|---|---|---|---|---|---|---|
| Router (trained) | 755 | 89.1% (87.0% to 91.4%) | 0.87 | 91.1% / 93.5% | 84.1% / 78.9% | n/a / n/a |
| Always light | 755 | 69.8% (66.6% to 73.2%) | 0.41 | 69.8% / 100.0% | n/a / 0.0% | n/a / n/a |
| LiteLLM complexity_router heuristic (1.109.1) | 755 | 28.7% (25.6% to 32.1%) | 0.15 | 37.5% / 0.6% | 29.1% / 93.9% | 0.0% / n/a |
| LiteLLM complexity_router heuristic_v2 (1.109.1) | 755 | 27.2% (24.0% to 30.5%) | 0.26 | 46.3% / 26.9% | 14.1% / 27.6% | n/a / n/a |
| LLM judge (zero-shot) | | not run yet (paid; estimate with `make eval-judge`) | | | | |

## Leave one suite out (English)

| Held-out suite | n | Labels | Router accuracy | Majority class (train) | Its accuracy |
|---|---|---|---|---|---|
| bigcodebench_hard | 148 | light 12, medium 136 | 90.5% | light | 8.1% |
| humaneval_plus | 164 | light 144, medium 20 | 52.4% | light | 87.8% |
| livecodebench | 19 | light 3, medium 16 | 78.9% | light | 15.8% |
| mbpp_plus | 378 | light 350, medium 28 | 57.7% | medium | 7.4% |
| tickets | 46 | light 18, medium 28 | 34.8% | light | 39.1% |

## Extra test: Hungarian tickets

Router trained on English only. Accuracy 63.0% (50.0% to 76.1%), macro-F1 0.44 on 46 tickets.

| Class | Support | Predicted | Precision | Recall |
|---|---|---|---|---|
| light | 18 | 1 | 100.0% | 5.6% |
| medium | 28 | 45 | 62.2% | 100.0% |
| heavy | 0 | 0 | n/a | n/a |

## Scope label against the model-success label

Model-success label: the cheapest ladder step that solved the task in the labelling run `20261129T205646Z-pilot` (ladder: light `cand-gpt-oss-20b`, medium `cand-gpt-oss-120b`, heavy `cand-sonnet-4-6`); none: no step solved it.

| Scope \ other | light | medium | heavy | none |
|---|---|---|---|---|
| light | 49 | 1 | 0 | 2 |
| medium | 26 | 5 | 3 | 10 |
| heavy | 0 | 0 | 0 | 0 |

Same label on 56.2% of 96 tasks; Cohen's kappa 0.20.

## Scope label against the ticket authors' difficulty (English tickets)

Authors' easy, medium, hard read as light, medium, heavy.

| Scope \ other | light | medium | heavy |
|---|---|---|---|
| light | 9 | 6 | 3 |
| medium | 4 | 20 | 4 |
| heavy | 0 | 0 | 0 |

Same label on 63.0% of 46 tasks; Cohen's kappa 0.32.

## Routing outcome on the labelling run's tasks

96 tasks, pass rate and cost from the measured answers (tasks no step solves count as failures for every strategy). Router decisions are out-of-fold. Prices: the tiers file used for the run.

| Strategy | Pass rate | Cost per 1,000 requests | Mix (light/medium/heavy) |
|---|---|---|---|
| always light | 78.1% | $0.433 | 96/0/0 |
| always medium | 82.3% | $0.739 | 0/96/0 |
| always heavy | 81.2% | $9.265 | 0/0/96 |
| route by the scope label itself | 81.2% | $0.655 | 52/44/0 |
| router, tau 0.5 | 81.2% | $0.679 | 40/56/0 |
| router, tau 0.6 | 81.2% | $0.686 | 36/60/0 |
| router, tau 0.7 | 81.2% | $0.687 | 33/63/0 |
| router, tau 0.8 | 82.3% | $0.697 | 28/68/0 |
| router, tau 0.85 | 82.3% | $0.711 | 23/73/0 |
| router, tau 0.9 | 82.3% | $0.726 | 13/83/0 |
| router, tau 0.95 | 82.3% | $0.737 | 1/95/0 |

## Limits

- The scope label is our rubric applied to the reference solution, not OTP's human label. How well it matches OTP's labels is known only on OTP's data.
- Labels within one benchmark suite are similar, so a text classifier can partly learn the suite; leave-one-suite-out shows how much.
