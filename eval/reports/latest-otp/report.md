# OTP run: routing against OTP's difficulty labels

46 tasks from `tasks.csv`. OTP labels: light 18, medium 28, heavy 0. Router `reports/latest-router-scope/router.json`, tau 0.7. Macro ROC-AUC 0.82. No model was called.

### Routing decision (tau 0.7)

Accuracy 76.1% (95% CI 63.0% to 89.1%), macro-F1 0.70.

| Level | Tasks | Predicted | Precision | Recall |
|---|---|---|---|---|
| light | 18 | 7 | 100.0% | 38.9% |
| medium | 28 | 39 | 71.8% | 100.0% |
| heavy | 0 | 0 | n/a | n/a |

Confusion (rows: OTP label; columns: routed to light, medium, heavy):

```
  light     7    11     0
 medium     0    28     0
  heavy     0     0     0
```

### Most likely class (no tau)

Accuracy 76.1% (95% CI 63.0% to 87.0%), macro-F1 0.72.

| Level | Tasks | Predicted | Precision | Recall |
|---|---|---|---|---|
| light | 18 | 11 | 81.8% | 50.0% |
| medium | 28 | 35 | 74.3% | 92.9% |
| heavy | 0 | 0 | n/a | n/a |

Confusion (rows: OTP label; columns: routed to light, medium, heavy):

```
  light     9     9     0
 medium     2    26     0
  heavy     0     0     0
```

## Per difficulty level

| OTP level | Tasks | Routed light | Routed medium | Routed heavy |
|---|---|---|---|---|
| light | 18 | 7 | 11 | 0 |
| medium | 28 | 0 | 28 | 0 |
| heavy | 0 | 0 | 0 | 0 |

Models from the registry (EUR): light to `otp-local-180b`, medium to `otp-local-180b`, heavy to `otp-local-320b`.
