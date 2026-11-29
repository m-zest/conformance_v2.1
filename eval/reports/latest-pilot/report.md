# Conformance Router: Pilot report

Generated 2026-11-29T17:00:41Z from `config.bedrock.yaml` (sha256 `104b2cd38670fd58`), configuration `78acd4099a8f8e62`, harness 1, sandbox 1. 1 samples per task and candidate; a candidate passes a task when at least 66% of its samples pass.

Tasks: 80 (humaneval_plus 20, livecodebench 20, mbpp_plus 20, tickets 20). Strategies are compared on 75 tasks: every task of this run.

Excluded because their reference solution fails in the sandbox: 10 tasks (listed in `datasets/selfcheck.json`).

Unusable answers (not counted): HTTP 429 13.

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

Spend of the run that produced this report: 1.2817 USD.

## Tasks passed per suite

Passed / answered tasks; a task counts as passed when at least 66% of its samples pass.

| Suite | qwen3-coder-30b | gpt-oss-20b | gpt-oss-120b | qwen3-235b | devstral-2 | haiku-4-5 | sonnet-4-6 |
|---|---|---|---|---|---|---|---|
| humaneval_plus | 18 / 20 | 18 / 20 | 18 / 20 | 19 / 20 | 19 / 20 | 16 / 17 | 15 / 18 |
| livecodebench | 8 / 20 | 17 / 20 | 18 / 20 | 12 / 20 | 6 / 20 | 10 / 17 | 15 / 19 |
| mbpp_plus | 17 / 20 | 17 / 20 | 18 / 20 | 17 / 20 | 17 / 20 | 15 / 19 | 16 / 18 |
| tickets | 10 / 20 | 17 / 20 | 17 / 20 | 17 / 20 | 11 / 20 | 14 / 19 | 18 / 20 |

## Pass@1 by suite

| Suite | qwen3-coder-30b | gpt-oss-20b | gpt-oss-120b | qwen3-235b | devstral-2 | haiku-4-5 | sonnet-4-6 |
|---|---|---|---|---|---|---|---|
| humaneval_plus | 90.0% | 90.0% | 90.0% | 95.0% | 95.0% | 94.1% | 83.3% |
| livecodebench | 40.0% | 85.0% | 90.0% | 60.0% | 30.0% | 58.8% | 78.9% |
| mbpp_plus | 85.0% | 85.0% | 90.0% | 85.0% | 85.0% | 78.9% | 88.9% |
| tickets | 50.0% | 85.0% | 85.0% | 85.0% | 55.0% | 73.7% | 90.0% |
| all | 66.2% | 86.2% | 88.8% | 81.2% | 66.2% | 76.4% | 85.3% |

| Candidate | SecurePass@1 | Cost per task | Output tokens | Reasoning tokens | p50 latency | p95 latency |
|---|---|---|---|---|---|---|
| cand-qwen3-coder-30b | 66.2% | $0.0005 | 689 | 0 | 1.1 s | 11.9 s |
| cand-gpt-oss-20b | 86.2% | $0.0005 | 1469 | 1191 | 4.4 s | 25.2 s |
| cand-gpt-oss-120b | 88.8% | $0.0008 | 1210 | 762 | 2.7 s | 24.1 s |
| cand-qwen3-235b | 81.2% | $0.0005 | 477 | 0 | 2.8 s | 8.0 s |
| cand-devstral-2 | 66.2% | $0.0012 | 557 | 0 | 2.8 s | 17.3 s |
| cand-haiku-4-5 | 76.4% | $0.0035 | 574 | 0 | 2.1 s | 7.3 s |
| cand-sonnet-4-6 | 85.3% | $0.0102 | 560 | 0 | 2.2 s | 13.1 s |

![Pass@1 by suite and candidate](pass_rates.png)

## Do the tiers differ?

| Suite | small | medium | large | Note |
|---|---|---|---|---|
| humaneval_plus | 90.0% | 90.0% | 83.3% | large tier is less than 10 points better than small: little to route on |
| livecodebench | 40.0% | 90.0% | 78.9% |  |
| mbpp_plus | 85.0% | 90.0% | 88.9% | large tier is less than 10 points better than small: little to route on |
| tickets | 50.0% | 85.0% | 90.0% |  |

Labels (cheapest ladder step that passes): large 2, medium 17, none 7, small 49 (none = no step passes).

## Strategies

| Strategy | Pass@1 (95% CI) | Quality retained | Cost per 1,000 tasks | Cost saved | p50 / p95 latency | Routing accuracy |
|---|---|---|---|---|---|---|
| always cand-qwen3-coder-30b | 65.3% (54.7% to 76.0%) | 76.6% | $0.4720 | 95.4% | 1.1 / 12.5 s | 65.3% |
| always cand-gpt-oss-20b | 86.7% (78.7% to 93.3%) | 101.6% | $0.4823 | 95.3% | 4.5 / 30.7 s |  |
| always cand-gpt-oss-120b | 88.0% (80.0% to 96.0%) | 103.1% | $0.8071 | 92.1% | 2.8 / 24.3 s | 22.7% |
| always cand-qwen3-235b | 81.3% (72.0% to 90.7%) | 95.3% | $0.4996 | 95.1% | 2.8 / 8.2 s |  |
| always cand-devstral-2 | 64.0% (53.3% to 76.0%) | 75.0% | $1.28 | 87.4% | 2.9 / 22.8 s |  |
| always cand-haiku-4-5 | 70.7% (60.0% to 80.0%) | 82.8% | $3.28 | 67.7% | 2.1 / 7.4 s |  |
| always cand-sonnet-4-6 | 85.3% (76.0% to 93.3%) | 100.0% | $10.16 | 0.0% | 2.2 / 13.1 s | 12.0% |
| oracle | 90.7% (82.7% to 97.3%) | 106.2% | $0.7830 | 92.3% | 1.3 / 19.0 s | 90.7% |
| random (oracle tier mix) | 72.9% (63.5% to 81.6%) | 85.4% | $1.71 | 83.2% | 1.1 / 12.5 s |  |
| prompt length rule | 74.7% (64.0% to 84.0%) | 87.5% | $4.61 | 54.6% | 1.2 / 20.8 s | 73.3% |
| keyword rule | 85.3% (77.3% to 93.3%) | 100.0% | $5.63 | 44.6% | 2.6 / 17.4 s | 22.7% |

![Cost against pass rate](pareto.png)

Quality retained and cost saved are relative to always using the large step. The random strategy is scored by its expectation. The length rule's thresholds were tuned on these same tasks, so its score here is optimistic.

## Reproduce

```bash
make eval-report RUN=pilot
```

rebuilds this report from the committed cache without calling any model.
