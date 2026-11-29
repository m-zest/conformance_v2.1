# Conformance Router: Pilot report

Generated 2026-11-29T20:56:46Z from `config.bedrock.yaml` (sha256 `104b2cd38670fd58`), configuration `9b9d9ee1df346367`, harness 1, sandbox 2. 1 samples per task and candidate; a candidate passes a task when at least 66% of its samples pass.

Tasks: 97 (bigcodebench_hard 19, humaneval_plus 20, livecodebench 20, mbpp_plus 18, tickets 20). Strategies are compared on 97 tasks: every task of this run.

Excluded because their reference solution fails in the sandbox: 17 tasks (listed in `datasets/selfcheck.json`).

Dropped as known benchmark defects (the official answer contradicts the task text, or the tests are flaky): `mbpp_plus/Mbpp-459` (the prompt asks to remove uppercase substrings; the official answer also removes digits and symbols); `mbpp_plus/Mbpp-806` (the official answer returns the last run of uppercase letters, not the longest (0 for 'Aaa')); `bigcodebench_hard/BigCodeBench-1040` (flaky: its socket-timing tests pass and fail on the same code (every model, run twice)).

## Candidates and prices

| Group | Model | Input $/M | Output $/M | Price confirmed |
|---|---|---|---|---|
| cand-qwen3-coder-30b | `bedrock/qwen.qwen3-coder-30b-a3b-v1:0` | 0.150 | 0.600 | no: LiteLLM 1.109.1 price table (Bedrock) |
| cand-gpt-oss-20b | `bedrock/openai.gpt-oss-20b-1:0` | 0.070 | 0.300 | no: LiteLLM 1.109.1 price table (Bedrock) |
| cand-gpt-oss-120b | `bedrock/openai.gpt-oss-120b-1:0` | 0.150 | 0.600 | no: LiteLLM 1.109.1 price table (Bedrock) |
| cand-qwen3-235b | `bedrock/qwen.qwen3-235b-a22b-2507-v1:0` | 0.220 | 0.880 | no: LiteLLM 1.109.1 price table (Bedrock) |
| cand-devstral-2 | `bedrock/mistral.devstral-2-123b` | 0.400 | 2.000 | no: LiteLLM 1.109.1 price table (Bedrock) |
| cand-haiku-4-5 | `bedrock/eu.anthropic.claude-haiku-4-5-20251001-v1:0` | 1.100 | 5.500 | no: LiteLLM 1.109.1 price table (Bedrock) |
| cand-sonnet-4-6 | `bedrock/eu.anthropic.claude-sonnet-4-6` | 3.300 | 16.500 | no: LiteLLM 1.109.1 price table (Bedrock) |

Ladder: small `cand-qwen3-coder-30b`, medium `cand-gpt-oss-120b`, large `cand-sonnet-4-6`.

Spend of the run that produced this report: 0.0000 USD.

## Tasks passed per suite

Passed / answered tasks; a task counts as passed when at least 66% of its samples pass.

| Suite | qwen3-coder-30b | gpt-oss-20b | gpt-oss-120b | qwen3-235b | devstral-2 | haiku-4-5 | sonnet-4-6 |
|---|---|---|---|---|---|---|---|
| bigcodebench_hard | 9 / 19 | 6 / 19 | 8 / 19 | 6 / 19 | 6 / 19 | 7 / 19 | 7 / 19 |
| humaneval_plus | 18 / 20 | 18 / 20 | 18 / 20 | 19 / 20 | 19 / 20 | 19 / 20 | 17 / 20 |
| livecodebench | 8 / 20 | 17 / 20 | 18 / 20 | 13 / 20 | 6 / 20 | 13 / 20 | 17 / 20 |
| mbpp_plus | 17 / 18 | 17 / 18 | 18 / 18 | 17 / 18 | 17 / 18 | 15 / 18 | 18 / 18 |
| tickets | 10 / 20 | 17 / 20 | 17 / 20 | 17 / 20 | 11 / 20 | 15 / 20 | 19 / 20 |

## Pass@1 by suite

| Suite | qwen3-coder-30b | gpt-oss-20b | gpt-oss-120b | qwen3-235b | devstral-2 | haiku-4-5 | sonnet-4-6 |
|---|---|---|---|---|---|---|---|
| bigcodebench_hard | 47.4% | 31.6% | 42.1% | 31.6% | 31.6% | 36.8% | 36.8% |
| humaneval_plus | 90.0% | 90.0% | 90.0% | 95.0% | 95.0% | 95.0% | 85.0% |
| livecodebench | 40.0% | 85.0% | 90.0% | 65.0% | 30.0% | 65.0% | 85.0% |
| mbpp_plus | 94.4% | 94.4% | 100.0% | 94.4% | 94.4% | 83.3% | 100.0% |
| tickets | 50.0% | 85.0% | 85.0% | 85.0% | 55.0% | 75.0% | 95.0% |
| all | 63.9% | 77.3% | 81.4% | 74.2% | 60.8% | 71.1% | 80.4% |

| Candidate | SecurePass@1 | Cost per task | Output tokens | Reasoning tokens | p50 latency | p95 latency |
|---|---|---|---|---|---|---|
| cand-qwen3-coder-30b | 63.9% | $0.0004 | 630 | 0 | 1.1 s | 10.0 s |
| cand-gpt-oss-20b | 76.3% | $0.0004 | 1391 | 1062 | 4.6 s | 23.1 s |
| cand-gpt-oss-120b | 80.4% | $0.0008 | 1185 | 697 | 2.9 s | 20.0 s |
| cand-qwen3-235b | 73.2% | $0.0005 | 484 | 0 | 3.5 s | 9.3 s |
| cand-devstral-2 | 60.8% | $0.0011 | 517 | 0 | 3.7 s | 13.7 s |
| cand-haiku-4-5 | 70.1% | $0.0033 | 538 | 0 | 2.1 s | 8.1 s |
| cand-sonnet-4-6 | 79.4% | $0.0095 | 522 | 0 | 2.4 s | 13.0 s |

![Pass@1 by suite and candidate](pass_rates.png)

## Do the tiers differ?

| Suite | small | medium | large | Note |
|---|---|---|---|---|
| bigcodebench_hard | 47.4% | 42.1% | 36.8% | large tier is less than 10 points better than small: little to route on |
| humaneval_plus | 90.0% | 90.0% | 85.0% | large tier is less than 10 points better than small: little to route on |
| livecodebench | 40.0% | 90.0% | 85.0% |  |
| mbpp_plus | 94.4% | 100.0% | 100.0% | small tier passes more than 90%: little to route on |
| tickets | 50.0% | 85.0% | 95.0% |  |

Labels (cheapest ladder step that passes): large 3, medium 20, none 12, small 62 (none = no step passes).

## Headline comparison

| Strategy | Pass@1 (95% CI) | Cost per 1,000 tasks | vs always large | vs always medium |
|---|---|---|---|---|
| always large: cand-sonnet-4-6 | 80.4% (72.2% to 87.6%) | $9.50 | baseline | -1.0 pts (-7.2 to +5.2), cost +1156% |
| always medium: cand-gpt-oss-120b | 81.4% (73.2% to 88.7%) | $0.7568 | +1.0 pts (-5.2 to +7.2), cost -92% |  |
| perfect router (ceiling) | 87.6% (80.4% to 93.8%) | $0.7469 | +7.2 pts (+2.1 to +12.4), cost -92% | +6.2 pts (+2.1 to +11.3), cost -1% |

Differences are in percentage points with a 95% paired bootstrap interval; an interval that contains 0 means the difference is not established on these tasks. The ceiling is an upper bound computed from the test results, not something a router has achieved.

## Strategies

| Strategy | Pass@1 (95% CI) | Quality retained | Cost per 1,000 tasks | Cost saved | p50 / p95 latency | Routing accuracy |
|---|---|---|---|---|---|---|
| always cand-qwen3-coder-30b | 63.9% (53.6% to 73.2%) | 79.5% | $0.4170 | 95.6% | 1.1 / 10.0 s | 63.9% |
| always cand-gpt-oss-20b | 77.3% (69.1% to 84.5%) | 96.2% | $0.4387 | 95.4% | 4.6 / 23.1 s |  |
| always cand-gpt-oss-120b | 81.4% (73.2% to 88.7%) | 101.3% | $0.7568 | 92.0% | 2.9 / 20.0 s | 20.6% |
| always cand-qwen3-235b | 74.2% (64.9% to 82.5%) | 92.3% | $0.4827 | 94.9% | 3.5 / 9.3 s |  |
| always cand-devstral-2 | 60.8% (51.5% to 71.1%) | 75.6% | $1.13 | 88.1% | 3.7 / 13.7 s |  |
| always cand-haiku-4-5 | 71.1% (61.9% to 79.4%) | 88.5% | $3.25 | 65.8% | 2.1 / 8.1 s |  |
| always cand-sonnet-4-6 | 80.4% (72.2% to 87.6%) | 100.0% | $9.50 | 0.0% | 2.4 / 13.0 s | 15.5% |
| perfect router (ceiling) | 87.6% (80.4% to 93.8%) | 109.0% | $0.7469 | 92.1% | 1.3 / 18.1 s | 87.6% |
| random (ceiling's tier mix) | 70.1% (62.5% to 78.1%) | 87.2% | $1.89 | 80.1% | 1.1 / 10.0 s |  |
| prompt length rule | 70.1% (60.8% to 79.4%) | 87.2% | $3.72 | 60.9% | 1.1 / 10.1 s | 69.1% |
| keyword rule | 78.4% (69.1% to 85.6%) | 97.4% | $5.91 | 37.8% | 2.7 / 14.4 s | 27.8% |

![Cost against pass rate](pareto.png)

Quality retained and cost saved are relative to always using the large step. The perfect router picks, for each task, the cheapest step that passes it, using the test results: it is the ceiling a trained router can approach, not a result. The random strategy is scored by its expectation. The length rule's thresholds were tuned on these same tasks, so its score here is optimistic.

## Reproduce

```bash
make eval-report RUN=pilot
```

rebuilds this report from the committed cache without calling any model.
