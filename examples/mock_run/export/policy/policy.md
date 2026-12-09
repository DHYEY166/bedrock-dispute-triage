# Fictional "Northwind Bank" card dispute policy (SYNTHETIC, for a demo only)

This is a made up policy for a made up bank. It is not real bank, card network or legal guidance.

- P1 Dispute window: a dispute must be filed within 120 days of the transaction. Later disputes go to human_review.
- P2 Small amounts: if the amount is under 100 USD and the customer has 0 prior disputes in the last 90 days, issue auto_credit.
- P3 Fraud signals: if the customer says the purchase is unauthorized and the purchase was not 3-D Secure authenticated, send to escalate_fraud.
- P4 Delivery proof: if the merchant provides signed delivery proof and the customer says the item was not received, send to human_review.
- P5 Merchant refund: if the merchant already issued a refund, use deny_with_reason and explain that the refund was issued.
- P6 Duplicate charge: a clear duplicate charge on the same order is an auto_credit for the duplicate amount, any amount under 1000 USD.
- P7 Missing information: if you cannot decide without more facts, use request_info and list what is missing.
- P8 Large amounts: any amount of 1000 USD or more always goes to human_review, unless P3 applies.
- P9 Repeat disputers: 3 or more prior disputes in the last 90 days always goes to human_review.

## Rule order

Some cases match more than one rule. Apply the rules in this order and stop at the first rule that matches:

1. P3 fraud. Fraud also comes before P8, which names P3 as its exception.
2. P9 repeat disputers.
3. P8 large amounts.
4. P1 dispute window.
5. P5 merchant refund.
6. P4 delivery proof.
7. P6 duplicate charge.
8. P2 small amounts.
9. P7 missing information. This is the default when no other rule matches.

When rules give the same outcome, the order does not matter.

Edge cases:

- A fraud case that is unauthorized and not 3-D Secure authenticated goes to escalate_fraud, even if it is older than 120 days. P3 comes before P1.
- A fraud claim that was 3-D Secure authenticated is not covered by P3. Follow the remaining rules in the order above. For example, an authenticated fraud claim under 100 USD with 0 prior disputes gets auto_credit from P2.

## Lookup tools (agent mode)

By default the triage agent gets only the dispute id, the transaction id, the customer id, the merchant id and the customer's claim. It must call lookup tools to get the facts that the rules use:

- `get_transaction(transaction_id)`: amount, merchant, MCC, date, days since the transaction, auth method, 3-D Secure, chip, device and IP country, delivery confirmed, merchant evidence.
- `get_dispute_history(customer_id)`: prior disputes and their outcomes over 12 months, and the count in the last 90 days.
- `get_merchant_profile(merchant_id)`: category, chargeback rate, risk level and refund policy.
- `get_policy_rule(rule_id)`: the text of one rule.

The rules and the rule order above do not change in agent mode. The merchant risk level is extra context only. No rule sends a case to escalate_fraud because of the merchant alone. Use `--no-tools` to run the old single-shot mode, where the full case is in the prompt.

All lookup data is synthetic.
