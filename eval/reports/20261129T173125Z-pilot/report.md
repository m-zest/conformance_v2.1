# Conformance Router: Pilot report

Generated 2026-11-29T17:31:25Z from `config.bedrock.yaml` (sha256 `104b2cd38670fd58`), configuration `088d86b7dfd2385a`, harness 1, sandbox 1. 1 samples per task and candidate; a candidate passes a task when at least 66% of its samples pass.

Tasks: 100 (bigcodebench_hard 20, humaneval_plus 20, livecodebench 20, mbpp_plus 20, tickets 20). Strategies are compared on 100 tasks: every task of this run.

Excluded because their reference solution fails in the sandbox: 17 tasks (listed in `datasets/selfcheck.json`).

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

Spend of the run that produced this report: 0.3077 USD.

## Tasks passed per suite

Passed / answered tasks; a task counts as passed when at least 66% of its samples pass.

| Suite | qwen3-coder-30b | gpt-oss-20b | gpt-oss-120b | qwen3-235b | devstral-2 | haiku-4-5 | sonnet-4-6 |
|---|---|---|---|---|---|---|---|
| bigcodebench_hard | 10 / 20 | 6 / 20 | 8 / 20 | 6 / 20 | 6 / 20 | 8 / 20 | 7 / 20 |
| humaneval_plus | 18 / 20 | 18 / 20 | 18 / 20 | 19 / 20 | 19 / 20 | 19 / 20 | 17 / 20 |
| livecodebench | 8 / 20 | 17 / 20 | 18 / 20 | 12 / 20 | 6 / 20 | 13 / 20 | 16 / 20 |
| mbpp_plus | 17 / 20 | 17 / 20 | 18 / 20 | 17 / 20 | 17 / 20 | 15 / 20 | 18 / 20 |
| tickets | 10 / 20 | 17 / 20 | 17 / 20 | 17 / 20 | 11 / 20 | 15 / 20 | 18 / 20 |

## Pass@1 by suite

| Suite | qwen3-coder-30b | gpt-oss-20b | gpt-oss-120b | qwen3-235b | devstral-2 | haiku-4-5 | sonnet-4-6 |
|---|---|---|---|---|---|---|---|
| bigcodebench_hard | 50.0% | 30.0% | 40.0% | 30.0% | 30.0% | 40.0% | 35.0% |
| humaneval_plus | 90.0% | 90.0% | 90.0% | 95.0% | 95.0% | 95.0% | 85.0% |
| livecodebench | 40.0% | 85.0% | 90.0% | 60.0% | 30.0% | 65.0% | 80.0% |
| mbpp_plus | 85.0% | 85.0% | 90.0% | 85.0% | 85.0% | 75.0% | 90.0% |
| tickets | 50.0% | 85.0% | 85.0% | 85.0% | 55.0% | 75.0% | 90.0% |
| all | 63.0% | 75.0% | 79.0% | 71.0% | 59.0% | 70.0% | 76.0% |

| Candidate | SecurePass@1 | Cost per task | Output tokens | Reasoning tokens | p50 latency | p95 latency |
|---|---|---|---|---|---|---|
| cand-qwen3-coder-30b | 63.0% | $0.0004 | 622 | 0 | 1.1 s | 9.7 s |
| cand-gpt-oss-20b | 74.0% | $0.0004 | 1379 | 1048 | 4.6 s | 22.9 s |
| cand-gpt-oss-120b | 78.0% | $0.0007 | 1171 | 682 | 2.9 s | 19.2 s |
| cand-qwen3-235b | 70.0% | $0.0005 | 482 | 0 | 3.5 s | 9.7 s |
| cand-devstral-2 | 59.0% | $0.0011 | 507 | 0 | 3.7 s | 13.2 s |
| cand-haiku-4-5 | 69.0% | $0.0033 | 544 | 0 | 2.1 s | 7.5 s |
| cand-sonnet-4-6 | 75.0% | $0.0094 | 518 | 0 | 2.4 s | 12.1 s |

![Pass@1 by suite and candidate](pass_rates.png)

## Do the tiers differ?

| Suite | small | medium | large | Note |
|---|---|---|---|---|
| bigcodebench_hard | 50.0% | 40.0% | 35.0% | large tier is less than 10 points better than small: little to route on |
| humaneval_plus | 90.0% | 90.0% | 85.0% | large tier is less than 10 points better than small: little to route on |
| livecodebench | 40.0% | 90.0% | 80.0% |  |
| mbpp_plus | 85.0% | 90.0% | 90.0% | large tier is less than 10 points better than small: little to route on |
| tickets | 50.0% | 85.0% | 90.0% |  |

Labels (cheapest ladder step that passes): large 3, medium 20, none 14, small 63 (none = no step passes).

## Strategies

| Strategy | Pass@1 (95% CI) | Quality retained | Cost per 1,000 tasks | Cost saved | p50 / p95 latency | Routing accuracy |
|---|---|---|---|---|---|---|
| always cand-qwen3-coder-30b | 63.0% (54.0% to 72.0%) | 82.9% | $0.4111 | 95.6% | 1.1 / 9.7 s | 63.0% |
| always cand-gpt-oss-20b | 75.0% (67.0% to 84.0%) | 98.7% | $0.4349 | 95.4% | 4.6 / 22.9 s |  |
| always cand-gpt-oss-120b | 79.0% (71.0% to 87.0%) | 103.9% | $0.7476 | 92.1% | 2.9 / 19.2 s | 20.0% |
| always cand-qwen3-235b | 71.0% (63.0% to 80.0%) | 93.4% | $0.4797 | 94.9% | 3.5 / 9.7 s |  |
| always cand-devstral-2 | 59.0% (50.0% to 68.0%) | 77.6% | $1.11 | 88.2% | 3.7 / 13.2 s |  |
| always cand-haiku-4-5 | 70.0% (62.0% to 79.0%) | 92.1% | $3.28 | 65.2% | 2.1 / 7.5 s |  |
| always cand-sonnet-4-6 | 76.0% (68.0% to 84.0%) | 100.0% | $9.42 | 0.0% | 2.4 / 12.1 s | 17.0% |
| oracle | 86.0% (79.0% to 93.0%) | 113.2% | $0.7311 | 92.2% | 1.3 / 17.9 s | 86.0% |
| random (oracle tier mix) | 68.4% (60.9% to 76.3%) | 90.0% | $2.01 | 78.7% | 1.1 / 9.7 s |  |
| prompt length rule | 69.0% (60.0% to 78.0%) | 90.8% | $3.62 | 61.6% | 1.1 / 9.2 s | 68.0% |
| keyword rule | 76.0% (68.0% to 84.0%) | 100.0% | $5.91 | 37.2% | 2.7 / 14.4 s | 27.0% |

![Cost against pass rate](pareto.png)

Quality retained and cost saved are relative to always using the large step. The random strategy is scored by its expectation. The length rule's thresholds were tuned on these same tasks, so its score here is optimistic.

## Reproduce

```bash
make eval-report RUN=pilot
```

rebuilds this report from the committed cache without calling any model.
