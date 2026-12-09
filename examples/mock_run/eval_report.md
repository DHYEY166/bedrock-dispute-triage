# Dispute triage eval report

> **MOCK RUN.** These results come from a simple rule script, not from Amazon Ergo. They only prove the file plumbing works. Do not quote them as model results.

Run id: 20261209T194012Z-4b40

Backend: mock  
Model: mock

## Summary

| Metric | Value |
| --- | --- |
| Rows | 40 |
| Labeled rows scored | 40 |
| Exact-match accuracy | 22/40 = 55% |
| Valid JSON after at most one repair | 40/40 = 100% |
| Rows that needed the repair retry | 0 |
| Input tokens | 0 |
| Output tokens | 0 |
| Cost at list price | n/a |
| Cost per case | n/a |
| Latency mean / p50 / p95 | n/a / n/a / n/a |

Accuracy counts a row as wrong if its output was invalid. Cost includes the repair retry.

## Decision mix

| Decision | Count |
| --- | --- |
| request_info | 16 |
| human_review | 12 |
| deny_with_reason | 7 |
| auto_credit | 5 |

## Per class

| Label | Rows | Correct | Recall | Precision |
| --- | --- | --- | --- | --- |
| auto_credit | 5 | 3 | 60% | 60% |
| request_info | 6 | 6 | 100% | 38% |
| escalate_fraud | 14 | 0 | 0% | n/a |
| deny_with_reason | 6 | 6 | 100% | 86% |
| human_review | 9 | 7 | 78% | 58% |

## Confusion matrix

Rows are the label. Columns are the model decision.

| label \ model | auto_credit | request_info | escalate_fraud | deny_with_reason | human_review |
| --- | --- | --- | --- | --- | --- |
| **auto_credit** | 3 | 2 | 0 | 0 | 0 |
| **request_info** | 0 | 6 | 0 | 0 | 0 |
| **escalate_fraud** | 1 | 7 | 0 | 1 | 5 |
| **deny_with_reason** | 0 | 0 | 0 | 6 | 0 |
| **human_review** | 1 | 1 | 0 | 0 | 7 |

## Mismatches

| Dispute | Label | Model | Clause | Reason |
| --- | --- | --- | --- | --- |
| D-1003 | escalate_fraud | human_review | P9 | MOCK RESULT for testing only. |
| D-1004 | escalate_fraud | human_review | P8 | MOCK RESULT for testing only. |
| D-1005 | escalate_fraud | auto_credit | P2 | MOCK RESULT for testing only. |
| D-1006 | escalate_fraud | human_review | P8 | MOCK RESULT for testing only. |
| D-1009 | escalate_fraud | request_info | P7 | MOCK RESULT for testing only. |
| D-1015 | escalate_fraud | request_info | P7 | MOCK RESULT for testing only. |
| D-1016 | escalate_fraud | deny_with_reason | P5 | MOCK RESULT for testing only. |
| D-1019 | escalate_fraud | human_review | P8 | MOCK RESULT for testing only. |
| D-1020 | escalate_fraud | human_review | P8 | MOCK RESULT for testing only. |
| D-1022 | escalate_fraud | request_info | P7 | MOCK RESULT for testing only. |
| D-1025 | auto_credit | request_info | P7 | MOCK RESULT for testing only. |
| D-1027 | human_review | auto_credit | P2 | MOCK RESULT for testing only. |
| D-1029 | human_review | request_info | P7 | MOCK RESULT for testing only. |
| D-1031 | escalate_fraud | request_info | P7 | MOCK RESULT for testing only. |
| D-1032 | auto_credit | request_info | P7 | MOCK RESULT for testing only. |
| D-1037 | escalate_fraud | request_info | P7 | MOCK RESULT for testing only. |
| D-1038 | escalate_fraud | request_info | P7 | MOCK RESULT for testing only. |
| D-1039 | escalate_fraud | request_info | P7 | MOCK RESULT for testing only. |

## Notes

- Labels come from a rule checker (see src/dispute_triage/labels.py). They are only as good as that checker.
- Cost uses the list prices in src/dispute_triage/pricing.py. Check your own bill after a run.
