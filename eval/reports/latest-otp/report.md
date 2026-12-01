# OTP run: routing against OTP's difficulty labels

46 tasks from `tasks.csv`. OTP labels: light 18, medium 28, heavy 0. Router `reports/latest-router-scope/router.json`, tau 0.7. Macro ROC-AUC 0.73. No model was called.

### Routing decision (tau 0.7)

Accuracy 65.2% (95% CI 52.2% to 78.3%), macro-F1 0.35.

| Level | Tasks | Predicted | Precision | Recall |
|---|---|---|---|---|
| light | 18 | 3 | 100.0% | 16.7% |
| medium | 28 | 42 | 64.3% | 96.4% |
| heavy | 0 | 1 | 0.0% | n/a |

Confusion (rows: OTP label; columns: routed to light, medium, heavy):

```
  light     3    15     0
 medium     0    27     1
  heavy     0     0     0
```

### Most likely class (no tau)

Accuracy 41.3% (95% CI 28.3% to 56.5%), macro-F1 0.23.

| Level | Tasks | Predicted | Precision | Recall |
|---|---|---|---|---|
| light | 18 | 42 | 40.5% | 94.4% |
| medium | 28 | 3 | 66.7% | 7.1% |
| heavy | 0 | 1 | 0.0% | n/a |

Confusion (rows: OTP label; columns: routed to light, medium, heavy):

```
  light    17     1     0
 medium    25     2     1
  heavy     0     0     0
```

## Per difficulty level

| OTP level | Tasks | Routed light | Routed medium | Routed heavy |
|---|---|---|---|---|
| light | 18 | 3 | 15 | 0 |
| medium | 28 | 0 | 27 | 1 |
| heavy | 0 | 0 | 0 | 0 |

## Which model takes each class

From the model registry (`serves` decides which model may take which class; OTP sets it). Prices are public Azure AI Foundry list prices per 1M tokens; reasoning tokens are billed as output.

| Scenario | Class | Model | Input price | Output price | Price source |
|---|---|---|---|---|---|
| with local models | light | `otp-local-180b` | 0.2 EUR | 0.6 EUR | ASSUMPTION: priced as gpt-oss-120b on Azure AI Foundry, Data Zone EU list price |
| with local models | medium | `otp-local-180b` | 0.2 EUR | 0.6 EUR | ASSUMPTION: priced as gpt-oss-120b on Azure AI Foundry, Data Zone EU list price |
| with local models | heavy | `otp-local-320b` | 0.3 EUR | 1.0 EUR | ASSUMPTION: priced as Llama 4 Maverick on Azure AI Foundry, Data Zone EU list price |
| cloud-only | light | `otp-gpt-5.6-luna` | 0.1975 EUR | 1.185 EUR | Azure AI Foundry list price, Data Zone EU (5.6 luna ShortCo Inp|Opt Std DZ, effective 2026-08-01) |
| cloud-only | medium | `otp-gpt-6.1` | 2.1545 EUR | 10.7725 EUR | Azure AI Foundry list price, Data Zone EU (6.1-sol ShortCo Inp|Opt Std DZ, effective 2026-10-01) |
| cloud-only | heavy | `otp-gpt-6.1` | 2.1545 EUR | 10.7725 EUR | Azure AI Foundry list price, Data Zone EU (6.1-sol ShortCo Inp|Opt Std DZ, effective 2026-10-01) |
