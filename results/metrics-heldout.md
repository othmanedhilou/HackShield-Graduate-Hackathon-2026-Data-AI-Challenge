# VeriClaim metrics: `heldout` set (30 claims)

| Metric | Value |
|---|---|
| Decision accuracy | 93.3 % |
| Route accuracy | 93.3 % |
| Decision + route both correct | 93.3 % |
| Fraud-risk label accuracy | 100.0 % |
| Required clauses cited | 90.0 % |
| Decisions without a valid citation (target 0) | 0.0 % |
| Payout exact match | 84.6 % |
| Automatic rate | 50.0 % |
| Human-review rate | 36.7 % |
| Fraud-review rate | 13.3 % |
| Fraud precision / recall / F1 | 100.0 % / 100.0 % / 100.0 % |
| Fraud review threshold | 0.5 |
| Schema errors | 0 |
| Latency mean / p95 per claim | 130.9 ms / 303.3 ms |
| Cost per claim | 0.0 EUR (No paid API: every step runs locally (rules, BM25, optional local YOLO on CPU).) |

## Route confusion matrix (rows = expected, columns = predicted)

| expected \ predicted | automatic | human_review | fraud_review |
|---|---|---|---|
| automatic | 15 | 2 | 0 |
| human_review | 0 | 9 | 0 |
| fraud_review | 0 | 0 | 4 |

## Fraud confusion matrix

| | flagged | not flagged |
|---|---|---|
| actual fraud | 4 | 0 |
| actual not fraud | 0 | 26 |

## Extraction exact match

| Field | Correct / total |
|---|---|
| quote_amount | 27 / 27 |
| quote_date | 27 / 27 |

## Per claim

| Claim | Expected | Got | Score | Amount (got / expected) | OK |
|---|---|---|---|---|---|
| HO-001 | covered/automatic/low | undetermined/human_review/low | 0.00 | None / 612.0 | **no** |
| HO-002 | covered/automatic/low | covered/automatic/low | 0.00 | 367.6 / 367.6 | yes |
| HO-003 | covered/automatic/low | covered/automatic/low | 0.00 | 1090.0 / 1090.0 | yes |
| HO-004 | covered/automatic/low | covered/automatic/low | 0.00 | 0.0 / 0.0 | yes |
| HO-005 | covered/automatic/low | covered/automatic/low | 0.00 | 2364.0 / 2364.0 | yes |
| HO-006 | covered/automatic/low | covered/automatic/low | 0.00 | 800.0 / 800.0 | yes |
| HO-007 | covered/automatic/low | covered/automatic/low | 0.00 | 532.4 / 532.4 | yes |
| HO-008 | covered/automatic/low | covered/automatic/low | 0.00 | 506.4 / 506.4 | yes |
| HO-009 | covered/automatic/low | covered/automatic/low | 0.00 | 600.0 / 600.0 | yes |
| HO-010 | covered/automatic/low | covered/automatic/low | 0.00 | 0.0 / 0.0 | yes |
| HO-011 | covered/automatic/low | covered/automatic/low | 0.00 | 640.0 / 640.0 | yes |
| HO-012 | covered/automatic/low | undetermined/human_review/low | 0.00 | None / 59.2 | **no** |
| HO-013 | undetermined/human_review/unknown | undetermined/human_review/unknown | 0.00 | None / None | yes |
| HO-014 | undetermined/human_review/low | undetermined/human_review/low | 0.00 | None / None | yes |
| HO-015 | undetermined/human_review/medium | undetermined/human_review/medium | 0.40 | None / None | yes |
| HO-016 | undetermined/human_review/low | undetermined/human_review/low | 0.00 | None / None | yes |
| HO-017 | undetermined/human_review/unknown | undetermined/human_review/unknown | 0.10 | None / None | yes |
| HO-018 | undetermined/human_review/low | undetermined/human_review/low | 0.00 | None / None | yes |
| HO-019 | undetermined/human_review/low | undetermined/human_review/low | 0.00 | None / None | yes |
| HO-020 | undetermined/human_review/unknown | undetermined/human_review/unknown | 0.10 | None / None | yes |
| HO-021 | undetermined/human_review/low | undetermined/human_review/low | 0.00 | None / None | yes |
| HO-022 | not_covered/automatic/low | not_covered/automatic/low | 0.00 | None / None | yes |
| HO-023 | not_covered/automatic/low | not_covered/automatic/low | 0.00 | None / None | yes |
| HO-024 | not_covered/automatic/low | not_covered/automatic/low | 0.00 | None / None | yes |
| HO-025 | not_covered/automatic/low | not_covered/automatic/low | 0.00 | None / None | yes |
| HO-026 | undetermined/fraud_review/high | undetermined/fraud_review/high | 0.80 | None / None | yes |
| HO-027 | undetermined/fraud_review/high | undetermined/fraud_review/high | 0.50 | None / None | yes |
| HO-028 | undetermined/fraud_review/high | undetermined/fraud_review/high | 0.50 | None / None | yes |
| HO-029 | undetermined/fraud_review/high | undetermined/fraud_review/high | 0.50 | None / None | yes |
| HO-030 | covered/automatic/low | covered/automatic/low | 0.20 | 440.0 / 440.0 | yes |

## Degraded modes (input or model unavailable)

| Mode | Routes | Covered automatically | Crashes |
|---|---|---|---|
| no_vision_model | {'human_review': 22, 'automatic': 4, 'fraud_review': 4} | 0 | 0 |
| photos_removed | {'human_review': 23, 'automatic': 4, 'fraud_review': 3} | 0 | 0 |
| documents_removed | {'human_review': 25, 'automatic': 4, 'fraud_review': 1} | 0 | 0 |
