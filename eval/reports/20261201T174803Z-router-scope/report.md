# Router on the scope-based label (light, medium, heavy)

English tasks: 3089; Hungarian tickets (extra test): 46. Headline metric: **leave-one-source-out**, the router tested on a source it was not trained on. No model calls in this report; the LLM judge's verdicts come from its own run.

## Labels per source

Rubric (`conformance_eval/scope.py`): an edit or a real patch is light up to 12 changed lines, medium up to 60, heavy above or across 3 or more files; new code is light up to 10 lines in one function, medium up to 60, heavy above or with 4 or more top-level functions or classes. Hand-written heavy tasks are heavy by construction.

| Source | Label from | light | medium | heavy | not labelled |
|---|---|---|---|---|---|
| bigcodebench_hard | reference solution | 12 | 136 | 0 | 0 |
| heavy_tasks | written as heavy | 0 | 0 | 40 | 0 |
| humaneval_plus | reference solution | 144 | 20 | 0 | 0 |
| livecodebench | reference solution | 3 | 16 | 0 | 156 |
| mbpp_plus | reference solution | 350 | 28 | 0 | 0 |
| swebench | size of the real fix | 1254 | 652 | 388 | 0 |
| tickets | reference solution | 36 | 56 | 0 | 0 |

## Headline: leave-one-source-out (router variant: content)

Pooled over all held-out sources (3089 tasks): accuracy 37.9% (36.3% to 39.6%) (always the most frequent class: 57.7%), macro-F1 0.30, macro ROC-AUC 0.44, Brier 1.03, calibration error 0.46.


The headline variant is the one with the best pooled held-out macro-F1 among: 'content'; 'content, balanced'; 'all'; 'all, balanced' (features: all or content only; balanced: classes weighted equally when fitting).

| Class | Support | Predicted | Precision | Recall |
|---|---|---|---|---|
| light | 1781 | 1147 | 59.3% | 38.2% |
| medium | 880 | 1729 | 26.9% | 52.8% |
| heavy | 428 | 213 | 12.2% | 6.1% |

Per held-out source (router trained on all other sources):

| Held-out source | n | Labels | Router accuracy | Router macro-F1 | Majority class of the rest | Its accuracy |
|---|---|---|---|---|---|---|
| bigcodebench_hard | 148 | light 12, medium 136 | 7.4% | 0.05 | light | 8.1% |
| heavy_tasks | 40 | heavy 40 | 0.0% | 0.00 | light | 0.0% |
| humaneval_plus | 164 | light 144, medium 20 | 87.8% | 0.47 | light | 87.8% |
| livecodebench | 19 | light 3, medium 16 | 31.6% | 0.31 | light | 15.8% |
| mbpp_plus | 378 | light 350, medium 28 | 77.5% | 0.51 | light | 92.6% |
| swebench | 2294 | heavy 388, light 1254, medium 652 | 30.4% | 0.25 | light | 54.7% |
| tickets | 46 | light 18, medium 28 | 41.3% | 0.22 | light | 39.1% |

## Baselines, scored the same way (per source and pooled)

None of these is trained on our data, so every source is held out for them by construction.

| Classifier | n | Pooled accuracy (95% CI) | Macro-F1 | light P / R | medium P / R | heavy P / R |
|---|---|---|---|---|---|---|
| Router (content), leave-one-source-out (headline) | 3089 | 37.9% (36.3% to 39.6%) | 0.30 | 59.3% / 38.2% | 26.9% / 52.8% | 12.2% / 6.1% |
| Router (content, balanced), leave-one-source-out | 3089 | 24.7% (23.2% to 26.2%) | 0.22 | 45.9% / 14.8% | 27.5% / 50.0% | 6.3% / 13.6% |
| Router (all), leave-one-source-out | 3089 | 30.1% (28.4% to 31.8%) | 0.22 | 50.2% / 22.1% | 23.8% / 60.2% | 7.6% / 1.4% |
| Router (all, balanced), leave-one-source-out | 3089 | 28.9% (27.2% to 30.6%) | 0.22 | 51.4% / 18.8% | 24.1% / 61.7% | 8.1% / 3.5% |
| LLM judge, zero-shot | | not run yet | | | | |
| LiteLLM complexity_router heuristic (1.109.1) | 3089 | 27.6% (26.2% to 29.3%) | 0.25 | 51.5% / 12.2% | 27.7% / 59.4% | 14.6% / 26.6% |
| LiteLLM complexity_router heuristic_v2 (1.109.1) | 3089 | 40.2% (38.5% to 41.9%) | 0.26 | 51.0% / 54.7% | 22.6% / 30.2% | 25.0% / 0.2% |

## Which features identify the source

A classifier asked to predict the source of a task from the router's features (5-fold cross-validation). High accuracy means the features carry the benchmark's fingerprint.

| Feature set | Source-prediction accuracy | Most frequent source alone |
|---|---|---|
| all (29 features) | 99.6% | 74.3% |
| content (18 features) | 77.8% | 74.3% |

Features that identify the source most (all features; mean absolute standardised weight):

| Feature | Weight |
|---|---|
| type_function | 0.93 |
| kw_add | 0.72 |
| log_prose_words | 0.70 |
| type_feature | 0.68 |
| kw_scope_rewrite | 0.67 |
| log_chars | 0.61 |
| log_code_lines | 0.44 |
| kw_scope_build | 0.40 |
| definitions | 0.37 |
| code_share | 0.36 |

Removed from the headline feature set as format rather than scope: `type_bug_fix`, `type_refactor`, `type_feature`, `type_function`, `type_contest`, `has_examples`, `big_numbers`, `code_share`, `log_code_lines`, `definitions`, `hungarian`.

Strongest features per source (all features): bigcodebench_hard: type_function, kw_scope_rewrite, log_code_lines; heavy_tasks: kw_scope_build, type_feature, kw_scope_rewrite; humaneval_plus: code_share, kw_scope_wide, type_function; livecodebench: type_contest, requirements, big_numbers; mbpp_plus: type_function, kw_add, type_refactor; swebench: files_mentioned, log_chars, definitions; tickets: kw_add, type_feature, log_prose_words.

## For reference only: cross-validation within the sources

Optimistic: train and test share sources, so the router can partly recognise the benchmark.

| Feature set | Accuracy (95% CI) | Macro-F1 | ROC-AUC |
|---|---|---|---|
| content | 57.8% (56.1% to 59.5%) | 0.33 | 0.62 |
| content, balanced | 46.6% (45.0% to 48.4%) | 0.30 | 0.61 |
| all | 56.8% (55.2% to 58.6%) | 0.36 | 0.67 |
| all, balanced | 48.2% (46.5% to 50.0%) | 0.38 | 0.63 |

## Extra test: Hungarian tickets

Router trained on all English tasks. Accuracy 39.1% (26.1% to 54.3%), macro-F1 0.31 on 46 tickets.

## How the scope label relates to other labels

SWE-bench Verified: human estimate of the time to fix (<15 min light, 15 min to 1 hour medium, more heavy).

| Scope \ human time | light | medium | heavy |
|---|---|---|---|
| light | 187 | 185 | 9 |
| medium | 7 | 64 | 17 |
| heavy | 0 | 12 | 19 |

Same label on 54.0% of 500 tasks; Cohen's kappa 0.24.

Bank tickets: the authors' easy, medium, hard.

| Scope \ authors | light | medium | heavy |
|---|---|---|---|
| light | 9 | 6 | 3 |
| medium | 4 | 20 | 4 |
| heavy | 0 | 0 | 0 |

Same label on 63.0% of 46 tasks; Cohen's kappa 0.32.

Labelling run `20261129T205646Z-pilot`: the cheapest ladder step that solved the task (none: no step solved it).

| Scope \ model success | light | medium | heavy | none |
|---|---|---|---|---|
| light | 49 | 1 | 0 | 2 |
| medium | 26 | 5 | 3 | 10 |
| heavy | 0 | 0 | 0 | 0 |

Same label on 56.2% of 96 tasks; Cohen's kappa 0.20.

## Routing outcome on the labelling run's tasks

96 tasks; pass rate and cost from the measured answers (Bedrock prices of the models that were run; reasoning tokens billed as output). Router decisions are held out by source.

| Strategy | Pass rate | Cost per 1,000 requests | Mix (light/medium/heavy) |
|---|---|---|---|
| always light | 78.1% | $0.433 | 96/0/0 |
| always medium | 82.3% | $0.739 | 0/96/0 |
| always heavy | 81.2% | $9.265 | 0/0/96 |
| route by the scope label itself | 81.2% | $0.655 | 52/44/0 |
| router, tau 0.5 | 82.3% | $0.605 | 58/38/0 |
| router, tau 0.6 | 81.2% | $0.742 | 22/73/1 |
| router, tau 0.7 | 82.3% | $0.838 | 1/93/2 |
| router, tau 0.8 | 79.2% | $6.086 | 0/49/47 |
| router, tau 0.85 | 80.2% | $7.212 | 0/26/70 |
| router, tau 0.9 | 81.2% | $8.835 | 0/6/90 |
| router, tau 0.95 | 81.2% | $9.265 | 0/0/96 |

## Limits

- The scope label is our rubric applied to the size of the work, not OTP's human label; the agreement tables above show how it relates to human estimates where they exist.
- SWE-bench issues describe a problem, not the size of the fix; the label comes from the fix that was made.
- The hand-written heavy tasks are ours; they are written in varied styles, but they are one source.
