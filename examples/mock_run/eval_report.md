# Dispute triage eval report

> **MOCK RUN.** These results come from a simple rule script, not from Amazon Ergo. They only prove the file plumbing works. Do not quote them as model results.

Run id: 20261209T212254Z-8de8

Backend: mock  
Model: mock

## Summary

| Metric | Value |
| --- | --- |
| Rows | 40 |
| Labeled rows scored | 40 |
| Exact-match accuracy | 40/40 = 100% |
| Valid JSON after at most one repair | 40/40 = 100% |
| Rows that needed the repair retry | 0 |
| Input tokens | 100,000 |
| Output tokens | 10,800 |
| Cost at list price | n/a |
| Cost per case | n/a |
| Latency mean / p50 / p95 | 0 ms / 0 ms / 0 ms |

Accuracy counts a row as wrong if its output was invalid. Cost includes the repair retry.

## Decision mix

| Decision | Count |
| --- | --- |
| escalate_fraud | 14 |
| human_review | 9 |
| deny_with_reason | 6 |
| request_info | 6 |
| auto_credit | 5 |

## Tool usage

Agent mode: each case gave the model only the dispute id, the transaction id, the customer id, the merchant id and the customer's claim. The model called lookup tools to get the facts. Tool data is synthetic.

| Metric | Value |
| --- | --- |
| Lookup tool calls, total | 120 |
| Lookup tool calls per case, mean | 3.00 |
| Lookup tool calls per case, max | 3 |
| Cases that used at least one tool | 40/40 |
| Cases that hit the tool turn limit | 0 |

| Tool | Cases that used it |
| --- | --- |
| get_dispute_history | 40 |
| get_merchant_profile | 40 |
| get_transaction | 40 |

Tokens and cost are summed over every model turn in a case, including the turns that asked for a tool. Compare with a --no-tools run of the same cases to see what the tool loop adds.

## Confident errors

Wrong decisions that the model gave with confidence 0.7 or higher. These skip the review queue, because the queue only flags low confidence or invalid output.

Confident errors: 0 of 0 mismatches (40 labeled cases).

## Per class

| Label | Rows | Correct | Recall | Precision |
| --- | --- | --- | --- | --- |
| auto_credit | 5 | 5 | 100% | 100% |
| request_info | 6 | 6 | 100% | 100% |
| escalate_fraud | 14 | 14 | 100% | 100% |
| deny_with_reason | 6 | 6 | 100% | 100% |
| human_review | 9 | 9 | 100% | 100% |

## Confusion matrix

Rows are the label. Columns are the model decision.

| label \ model | auto_credit | request_info | escalate_fraud | deny_with_reason | human_review |
| --- | --- | --- | --- | --- | --- |
| **auto_credit** | 5 | 0 | 0 | 0 | 0 |
| **request_info** | 0 | 6 | 0 | 0 | 0 |
| **escalate_fraud** | 0 | 0 | 14 | 0 | 0 |
| **deny_with_reason** | 0 | 0 | 0 | 6 | 0 |
| **human_review** | 0 | 0 | 0 | 0 | 9 |

## Notes

- Labels come from a rule checker (see src/dispute_triage/labels.py). They are only as good as that checker.
- Cost uses the list prices in src/dispute_triage/pricing.py. Check your own bill after a run.
