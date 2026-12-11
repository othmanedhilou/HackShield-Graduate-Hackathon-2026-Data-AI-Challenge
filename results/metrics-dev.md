# VeriClaim metrics: `dev` set (4 claims)

| Metric | Value |
|---|---|
| Decision accuracy | 100.0 % |
| Route accuracy | 100.0 % |
| Decision + route both correct | 100.0 % |
| Fraud-risk label accuracy | 100.0 % |
| Required clauses cited | 100.0 % |
| Decisions without a valid citation (target 0) | 0.0 % |
| Payout exact match | 100.0 % |
| Automatic rate | 50.0 % |
| Human-review rate | 25.0 % |
| Fraud-review rate | 25.0 % |
| Fraud precision / recall / F1 | 100.0 % / 100.0 % / 100.0 % |
| Fraud review threshold | 0.5 |
| Schema errors | 0 |
| Latency mean / p95 per claim | 21.9 ms / 53.8 ms |
| Cost per claim | 0.0 EUR (No paid API: every step runs locally (rules, BM25, optional local YOLO on CPU).) |

## Route confusion matrix (rows = expected, columns = predicted)

| expected \ predicted | automatic | human_review | fraud_review |
|---|---|---|---|
| automatic | 2 | 0 | 0 |
| human_review | 0 | 1 | 0 |
| fraud_review | 0 | 0 | 1 |

## Fraud confusion matrix

| | flagged | not flagged |
|---|---|---|
| actual fraud | 1 | 0 |
| actual not fraud | 0 | 3 |

## Extraction exact match

| Field | Correct / total |
|---|---|
| quote_amount | 3 / 3 |
| quote_date | 3 / 3 |

## Per claim

| Claim | Expected | Got | Score | Amount (got / expected) | OK |
|---|---|---|---|---|---|
| CLM-SYN-001 | covered/automatic/low | covered/automatic/low | 0.00 | 1550.0 / 1550.0 | yes |
| CLM-SYN-002 | undetermined/human_review/unknown | undetermined/human_review/unknown | 0.00 | None / None | yes |
| CLM-SYN-003 | undetermined/fraud_review/high | undetermined/fraud_review/high | 1.00 | None / None | yes |
| CLM-SYN-004 | not_covered/automatic/low | not_covered/automatic/low | 0.00 | None / None | yes |

## Degraded modes (input or model unavailable)

| Mode | Routes | Covered automatically | Crashes |
|---|---|---|---|
| no_vision_model | {'automatic': 2, 'human_review': 1, 'fraud_review': 1} | 1 | 0 |
| photos_removed | {'human_review': 2, 'fraud_review': 1, 'automatic': 1} | 0 | 0 |
| documents_removed | {'human_review': 2, 'fraud_review': 1, 'automatic': 1} | 0 | 0 |
