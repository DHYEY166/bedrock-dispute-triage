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
