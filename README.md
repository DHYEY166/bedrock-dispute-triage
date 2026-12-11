# bedrock-dispute-triage

Ergo decides. People supervise in Amazon Quick.

A model reads each case in a queue and a written policy. It picks an outcome and explains why. Then you measure how often it was right, and a team reviews the doubtful cases in Amazon Quick.

The worked example is payment disputes. The pattern is general. You need three things: a **policy** (written rules), a **queue** (cases), and a **measurement** (labels and a score). Swap the policy and the data, and the same code works for claims, refunds, support tickets or access requests. See [Use it for something else](#use-it-for-something-else).

All data here is synthetic. The bank and the policy are made up. This is a demo, not financial or legal guidance.

## What it does

1. **Triage.** Amazon Ergo on Amazon Bedrock reads each case and the policy. It returns JSON: a decision, a confidence, the policy clause, a short reason, and missing info.
2. **Validate.** The JSON is checked against a schema. If it is invalid, the tool asks once for a fix. The retry counts in tokens and cost.
3. **Check.** Ergo reads two judgment facts out of the case texts, plain code checks its quotes, and the policy rules in `data/policy_rules.yaml` decide the case too. If the rules disagree with Ergo, Ergo gets one retry. If it still disagrees, the case goes to a person. See [Policy checker](#policy-checker-and-judgment-facts).
4. **Log.** Tokens, list-price cost and latency are recorded for every case, and every raw model reply is saved.
5. **Evaluate.** A Markdown report shows accuracy, a per-class table, a confusion matrix, JSON validity and cost.
6. **Export for Amazon Quick.** Results, a review queue, a dashboard and a two-file Quick pack are written locally. S3 upload is optional.
7. **Supervise in Quick.** A local MCP server lets the Quick desktop app read the results and start runs. A person works through the review queue and decides.

## Architecture

```mermaid
flowchart LR
    P[policy.md] --> T
    C[cases CSV with labels] --> T
    T[dispute-triage CLI] -->|Converse API| E[Amazon Ergo on Bedrock<br/>us.amazon.ergo-1.0]
    E --> T
    T --> V{valid JSON?}
    V -->|no, one retry| E
    T --> R[results.csv + Quick export]
    R --> EV[eval report]
    R --> D[dashboard.html + PNG]
    R --> QP[Quick pack<br/>xlsx + pdf]
    R --> M[local MCP server<br/>dispute-triage mcp]
    M <-->|stdio| QD[Quick desktop app<br/>local connector]
    QP -.->|drag and drop, browser only| SP[Quick Space or chat]
    R -.->|--s3-bucket| S3[(Amazon S3)]
    S3 -.-> KB[Quick knowledge base<br/>Enterprise]
    QD --> H((Human reviewer))
    SP --> H
    KB --> H
```

Solid arrows are automatic. Dotted arrows are optional. The main Quick path is the local MCP server in the desktop app. The Quick pack is the browser fallback. The S3 knowledge base needs a Quick Enterprise account. See [Connect to Amazon Quick](#connect-to-amazon-quick).

## Quick start (no AWS needed)

Python 3.10 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
dispute-triage run --mock
```

`--mock` makes no AWS calls. A small rule script stands in for the model. It only proves the plumbing works. Mock results are not model results.

## The interactive app

A Streamlit app lets you click through a run, try your own case, read the rules, and compare two runs. The static `dashboard.html` still works and needs no install.

```bash
pip install -e ".[ui]"
dispute-triage run --mock
dispute-triage app                      # reads out/, opens http://localhost:8501
# or
streamlit run app/triage_app.py
```

Pass `--export-dir` to read runs from another folder and `--port` to change the port. There are four pages.

| Page | What you do there |
| --- | --- |
| Overview | Pick a run. Click a bar, a confusion matrix square or a rule bar to filter the case table. Open a case to see its facts, quotes, rule path and checker result |
| Try a case | Edit one dispute and watch rules P1 to P9 decide it, step by step. Rules only mode is free and makes no AWS calls. Live Ergo mode runs the real pipeline for that one case |
| Policy explorer | Read each rule in order, with a plain description and an example case from the data |
| Run compare | Pick two runs and see where their decisions differ |

Live Ergo mode needs `AWS_PROFILE` and the us-east-1 Region. The Run button stays off until they are set. See [docs/app.md](docs/app.md) for the details.

## Connect to Amazon Quick

Detailed steps for all three paths are in [docs/quick-setup.md](docs/quick-setup.md).

1. **Free plan + desktop app (main path).** Run `dispute-triage quick-connect`, add the config as a local connector in the Quick desktop app, and Quick can read the results and start Ergo runs. No drag and drop.
2. **Web only (fallback).** Drag the two-file Quick pack (`quick_pack.xlsx` and `dashboard.pdf`) into a Quick Space or chat.
3. **Console Quick (advanced, optional).** Upload the export to S3 with `--s3-bucket` and connect the bucket to Quick. Needs a Quick Enterprise subscription.

```bash
dispute-triage run --mock
dispute-triage quick-connect --write out/quick-mcp-config.json
```

Check your Quick plan before you rely on the desktop app. The pricing page lists desktop for Free, and the desktop FAQ lists it for Plus and up.

## Run it live

Complete [docs/aws-setup.md](docs/aws-setup.md) first. It covers Bedrock access, the IAM policy, and CLI credentials. Then:

```bash
dispute-triage run --limit 3     # cheap smoke test
dispute-triage run               # all 40 cases
```

Defaults: Region `us-east-1`, model ID `us.amazon.ergo-1.0`, max tokens 8192.

### The four live runs

The live runs in this repo were made with an AWS profile named `cb-builder`. Use your own profile name. Sign in once, then run from the repo folder with the venv active. Each run writes to its own folder, so the results, tool traces and raw replies do not mix. If `dispute-triage` is not on your PATH, use `python -m dispute_triage` instead.

```bash
aws login --profile cb-builder
export AWS_PROFILE=cb-builder
aws sts get-caller-identity   # check the sign-in

# 40 cases, agent mode (Ergo calls the lookup tools)
dispute-triage run --cases data/disputes.csv --data-dir data \
  --output out/live/d40_tools/results.csv --export-dir out/live/d40_tools/export \
  --report out/live/d40_tools/eval_report.md

# 40 cases, single shot (no tools)
dispute-triage run --no-tools --cases data/disputes.csv \
  --output out/live/d40_notools/results.csv --export-dir out/live/d40_notools/export \
  --report out/live/d40_notools/eval_report.md

# holdout (34 hand-labeled cases), agent mode
dispute-triage run --cases data/holdout/disputes_holdout.csv --data-dir data/holdout \
  --output out/live/holdout_tools/results.csv --export-dir out/live/holdout_tools/export \
  --report out/live/holdout_tools/eval_report.md

# holdout, single shot (no tools)
dispute-triage run --no-tools --cases data/holdout/disputes_holdout.csv \
  --output out/live/holdout_notools/results.csv --export-dir out/live/holdout_notools/export \
  --report out/live/holdout_notools/eval_report.md
```

The checker is on by default, so each case makes at least two Ergo calls (the decision and the fact extraction) and a third on a disagreement. Add `--no-checker` to repeat an old run exactly.

## Commands

| Command | What it does |
| --- | --- |
| `dispute-triage triage` | Decide each case. Write `out/results.csv` and the Quick export |
| `dispute-triage eval` | Score a results CSV. Write `out/eval_report.md` |
| `dispute-triage run` | Triage, then eval |
| `dispute-triage dashboard` | Rebuild the dashboard and the Quick pack from existing runs. Add `--region us-east-1` to label an older run that did not record its Region |
| `dispute-triage app` | Open the interactive app. Needs `pip install -e ".[ui]"` |
| `dispute-triage mcp` | Run the local MCP server (stdio) that the Quick desktop app connects to |
| `dispute-triage quick-connect` | Print the MCP config for the Quick desktop app and copy it to the clipboard |
| `dispute-triage generate-data` | Rewrite the synthetic cases and labels |

Useful flags for `triage` and `run`:

| Flag | Meaning |
| --- | --- |
| `--mock` | No AWS calls |
| `--no-tools` | Old single-shot mode: the full case is in the prompt and the model calls no lookup tools |
| `--max-tool-turns N` | Max rounds of lookup tool calls per case in agent mode (default 6) |
| `--data-dir` | Folder with the synthetic lookup tables (default `data`). `data/holdout` works directly |
| `--cases` | Another name for `--input`, the cases CSV |
| `--no-checker` | Do not extract facts or check the decision against the policy rules (the old behavior). The checker columns stay empty |
| `--no-raw-log` | Do not save the raw model replies to `raw_replies/` |
| `--limit N`, `--only D-1001,D-1002` | Run a subset |
| `--region`, `--model-id`, `--max-tokens` | Override the defaults. Environment variables `DISPUTE_TRIAGE_REGION`, `DISPUTE_TRIAGE_MODEL_ID` and `DISPUTE_TRIAGE_MAX_TOKENS` also work. Flags win |
| `--workers N` | Parallel requests (default 1) |
| `--review-threshold 0.7` | Confidence below this goes to the review queue |
| `--export-dir` | Where the Quick export is written (default `out/export`) |
| `--s3-bucket B --s3-prefix P` | Also upload the export and the Quick pack to S3, and write the manifests. Not allowed with `--mock` |
| `--no-dashboard` | Skip the dashboard and the Quick pack |
| `--no-png` | Skip the PNG charts |
| `--open` | Open the Quick pack folder and the Quick page |
| `--decisions a,b,c`, `--system "..."` | Use another set of outcomes or role text |
| `--input`, `--policy`, `--output`, `--report` | File paths |

Two profiles are supported out of the box for cost: `us.amazon.ergo-1.0` and `global.amazon.ergo-1.0`. For any other model ID the cost column is blank.

## Agent mode: Ergo calls lookup tools

By default, `dispute-triage run` is an agent loop on the Bedrock Converse API (`toolConfig`). Each case gives the model only the ids and the customer's claim. The model calls lookup tools itself, reads the results, and then returns its JSON decision.

| Tool | Returns |
| --- | --- |
| `get_transaction` | amount, merchant, MCC, date, auth method, 3-D Secure, chip, device and IP country |
| `get_dispute_history` | prior disputes and outcomes over 12 months, count in the last 90 days |
| `get_merchant_profile` | chargeback rate, category, risk level, refund policy |
| `get_policy_rule` | the text of one policy rule |

The lookup tables are `data/transactions.csv`, `data/dispute_history.csv` and `data/merchants.csv`. They are synthetic and deterministic. Amazon Ergo supports client-side tool use with the Converse API: see the [Ergo model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0.html).

- The loop stops after `--max-tool-turns` rounds of tool calls (default 6). After that the tool answers with an error that asks for the final decision. If the model keeps calling tools, the case ends as an error.
- Tokens, cost and latency are summed over every model turn of a case.
- The final answer is the same JSON decision as before, plus `tools_used` and short `evidence` that cites fetched fields.
- `--mock` simulates a fixed tool trace with no AWS calls. It is a rule script, not Ergo.
- `--no-tools` runs the old single-shot mode, where the full case is in the prompt. Compare the two for accuracy and cost.

```bash
dispute-triage run --mock                 # agent mode, no AWS
dispute-triage run --mock --no-tools      # single shot, no AWS
```

Tool traces are saved to `out/tool_traces/<run_id>.json`. `results.csv` has the columns `tools_mode`, `tool_calls`, `tools_used`, `tool_turns`, `evidence` and `tool_cap_hit`. The eval report has a Tool usage section, the dashboard has two tool charts, and the Quick pack has a Tool trace sheet.

## Policy checker and judgment facts

After Ergo decides a case, a deterministic checker compares that decision with the written policy. It runs in agent mode and in single-shot mode, and it is on by default.

**1. Judgment facts.** Most rules read plain columns: the amount, the days, the prior dispute count, the 3-D Secure flag, the reason code and the merchant evidence. Two questions need a careful read of free text, so Ergo answers them in a separate extraction call (`src/dispute_triage/facts.py`):

| Fact | Values | Quote may come from |
| --- | --- | --- |
| `same_order_duplicate` | yes, no, unsure | `customer_narrative` (or `merchant_evidence`) |
| `signed_delivery_proof` | yes, no | `merchant_evidence` only |

The reply must be strict JSON with a value, a quote and the source field for each fact. An invalid reply gets one repair retry. Then plain code checks that each quote really appears in the named text, ignoring case and extra whitespace. A missing quote for a yes, a made-up quote, or a quote from a field it may not come from downgrades the answer to the careful value (duplicate to unsure, signed proof to no) and is recorded in `quote_problems`. There are no keyword lists or regexes for these facts in the real path. Wording such as "POD with signature" or "recipient signed" works because Ergo reads it and has to quote it.

**2. The story can only make a decision more careful.** This is the decision rule of this project. The structured data decides. The customer's own words can block a refund but never earn one, and never cancel a fraud escalation:

- P6 (duplicate charge refund) needs the reason code `duplicate_charge` **and** `same_order_duplicate = yes`. A story that shows two separate orders, or a customer who is not sure, blocks the refund and the case falls to the later rules (usually P7, request_info).
- A story that describes a duplicate does nothing when the reason code is something else.
- P3 (fraud) reads only the reason code and the 3-D Secure flag. The story is ignored.
- P4 (signed delivery proof) needs `signed_delivery_proof = yes`, quoted from the merchant evidence, and the reason `item_not_received`. The customer saying "someone signed for it" is not proof.
- P2 (small amounts) stays data only.

**3. Checker and retry.** The rules engine (`policy_engine.py`) decides the case from the data plus the two facts. If Ergo agrees, the route is `accept`. If not, Ergo gets one retry that shows the facts, but not the rules' decision or the rule id. In agent mode the retry continues the same Converse conversation. If Ergo then agrees, the route is `accept`. If it still disagrees, the route is `human_review`. The `decision` column always keeps Ergo's latest valid decision. The rule decision is never written over it, and it sits in its own column.

**The retry does not reveal the answer.** The retry tells Ergo that its decision does not match the policy rules. It shows Ergo's own decision, the judgment facts with their quotes, and the structured facts. It does not say what the rules decided or which rule decided. Ergo has to read the policy again and decide for itself.

Why: a retry that names the rules' decision lets the model copy it instead of checking the policy. A model comparison with the checker run both ways, on 74 synthetic cases (40 original and 34 holdout), showed this. With the answer in the retry, weaker models scored much higher than without it: Mistral Large 3 went from 90.5% to 100%, Nova 2 Lite from 77.0% to 96.0%, DeepSeek V3.2 from 74.3% to 91.9%, and Qwen3 32B from 83.8% to 96.0%. The stronger models changed by one case or less. gpt-oss-120b, gpt-oss-20b and Ergo scored 98.7%, 97.3% and 98.7% with the answer hidden, and 97.3%, 96.0% and 98.7% with it shown. So the score with the answer in the retry measured copying, not judgment. The rules' decision is still saved and shown to people, in the `rule_decision` and `rule_id` columns and in the app.

**4. Never crash.** A broken row (a missing or non-numeric field, a short row), a failed extraction, an invalid reply after the repair, or an unexpected error affects only that case. It gets route `human_review` with the reason in `error`, and the run goes on. Only setup errors such as access denied stop a run.

**5. Raw reply log.** Every model reply is saved, one JSON line per reply, to `raw_replies/<run_id>.jsonl` next to the results file (`out/raw_replies/` by default). Each line has `dispute_id`, `stage` (`triage`, `agent_final`, `extraction` or `checker_retry`), `attempt` (2 is the repair retry) and `text`. `--no-raw-log` turns it off. A log that cannot be written gives a warning and the run goes on.

The eval report has a Checker section: final agreement, first-pass disagreements, retries that resolved them, and with labels the wrong decisions caught, the false alarms and the misses. A case the checker sent to a person is also in the review queue with the reason `checker_human_review`.

`--mock` uses a crude offline stand-in for the extraction. It is not AI and not the real path: a story with the word "twice" counts as a duplicate, and only the exact evidence value "signed delivery proof attached" counts as signed proof. On the 40 cases it matches the hand-read facts. On the holdout it misreads some stories on purpose, which shows the checker routing cases to a person.

### Holdout set

`data/holdout/` has 34 extra synthetic cases, labeled by hand from the policy text and not by `labels.py`: edge values, rule clashes, stories that disagree with the data, and judgment calls. It has two extra columns, `label_rationale` and `kind`. Like `label`, they are never sent to any prompt. Run it with `--cases data/holdout/disputes_holdout.csv --data-dir data/holdout`. See [data/holdout/README.md](data/holdout/README.md).

## Output files

`out/results.csv` has the case columns, then the model output (decision, confidence, policy clause, reason, missing info), then checks and metrics (valid JSON, repaired, attempts, tokens, cost, latency, error, backend, model ID), then the checker columns, then the label. The label and the holdout notes (`label_rationale`, `kind`) are never sent to the model.

| Checker column | Meaning |
| --- | --- |
| `extracted_facts` | JSON with the value, quote and source of each judgment fact, after the quote check |
| `quote_problems` | quotes that failed the check, separated by `; ` (empty when all were fine) |
| `rule_decision`, `rule_id` | what the policy rules decide, and the rule that decided |
| `checker_agrees` | True when Ergo's final decision matches the rules |
| `checker_retry` | True when the first decision disagreed and Ergo got the retry |
| `route` | `accept`, or `human_review` when the checker sends the case to a person |

Tokens and cost include the extraction call and the retry. With `--no-checker` these columns are left out.

`out/eval_report.md` has the summary, decision mix, per-class table, confusion matrix and the mismatches. A row with invalid output counts as wrong.

### Export for Amazon Quick

`out/export/` (and the same keys in S3 under the prefix `dispute-triage/`):

```text
results/run_id=<RUN_ID>/results.csv
review_queue/run_id=<RUN_ID>/review_queue.csv
summaries/run_id=<RUN_ID>/run_summary.json
policy/policy.md
manifests/results_manifest.json          only with --s3-bucket
manifests/review_queue_manifest.json     only with --s3-bucket
```

Each folder holds one kind of CSV with the same columns in every run, because a Quick Sight manifest needs that. The files are UTF-8 CSV without a byte order mark. The review queue holds cases with confidence below the threshold or with invalid output. If nothing is flagged, no queue file is written.

Each run also builds:

- `out/dashboard/dashboard.html`, a single offline file (charts included, no internet needed), plus PNG copies in `out/dashboard/png/`. It has a run header (run id, model, Region, date, mode), eight key number cards, decision charts, a per-rule table, a Checker panel and a case table you can sort, filter and expand. The colors and fonts are in [docs/design.md](docs/design.md).
- `out/quick_pack/run_id=<RUN_ID>/` with two files: `quick_pack.xlsx` (sheets Results, Review queue, Summary, Tool trace, Policy) and `dashboard.pdf`.

## Sample output (MOCK, not Ergo)

This is from `dispute-triage run --mock`. The full files are in [examples/mock_run](examples/mock_run). Tokens and cost are zero because no model was called.

```text
accuracy: 40/40 = 100%
review queue: 6 of 40 cases
```

The mock applies the policy rules in the policy's rule order, the same order as the label checker, so it matches every label. It is a rule script, not Ergo, and says nothing about Ergo. Run it live and read your own report.

## IAM permissions

The IAM user or role that runs the tool needs `bedrock:InvokeModel` (the Converse API uses it) on:

- the inference profile ARN: `arn:aws:bedrock:us-east-1:ACCOUNT_ID:inference-profile/us.amazon.ergo-1.0`
- the foundation model ARN in each Region the profile routes to: `arn:aws:bedrock:us-east-1::foundation-model/amazon.ergo-1.0` and `arn:aws:bedrock:us-east-2::foundation-model/amazon.ergo-1.0`

From us-east-1, the US profile routes to us-east-2. For the S3 export it also needs `s3:PutObject` on `arn:aws:s3:::BUCKET/dispute-triage/*`. The full policy JSON, with the global profile, is in [docs/aws-setup.md](docs/aws-setup.md).

## Cost

Ergo list prices per 1M tokens (Standard tier, from the [model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0.html)):

| Profile | Input | Output | Cache read | Cache write (TTL 30 mins) |
| --- | --- | --- | --- | --- |
| `us.amazon.ergo-1.0` | 1.10 USD | 3.30 USD | 0.033 USD | 1.375 USD |
| `global.amazon.ergo-1.0` | 1.00 USD | 3.00 USD | 0.03 USD | 1.25 USD |

The tool prints the cost of every run in the report. It is a list price estimate from the token counts that Bedrock returns. Check Cost Explorer or your bill for the real number. **Prompt caching.** Amazon Ergo supports implicit prompt caching. When it applies, the Converse `usage.inputTokens` field counts only the input tokens that were not read from or written to the cache. The full input is `inputTokens + cacheReadInputTokens + cacheWriteInputTokens` ([prompt caching docs](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html)). The `input_tokens` column is this full input. The columns `uncached_input_tokens`, `cache_read_tokens` and `cache_write_tokens` show the split. Cost uses the separate cache read and cache write rates above. The raw usage of every model turn is saved in the tool trace file.

## Limits

- The data and the policy are synthetic. Real dispute rules come from card networks and your bank, and real customer data needs real controls. Keep a person in the loop for anything that moves money.
- Labels come from a rule checker (`src/dispute_triage/labels.py`). The score is only as good as that checker. Read some rows before you trust a number.
- The model reads the policy and decides. It does not run the checker. Two rules can overlap. The policy states the rule order in its "Rule order" section, and the checker uses the same order. Some mismatches can still come from wording that is open to reading, so read the mismatch list before blaming the model.
- Ergo has no in-Region option. Requests from us-east-1 can be served in us-east-2.
- Output is checked and repaired once. After that, a case falls back to `human_review` and is flagged as invalid.
- Amazon Quick: Quick Sight dashboards and S3 knowledge bases need an Enterprise account. The desktop app connector and file uploads work on personal accounts. The Space is a copy of the files you uploaded.
- The local MCP server only works while your computer is on and the desktop app is running. A run started from chat with `mock=false` calls Ergo and costs money. It is capped at 50 cases.
- Reviewer decisions are not written back anywhere.
- The mock mode only knows the five dispute decisions. The mock is a rule script that copies the label checker's rule order, so a mock score of 100% proves the plumbing works, not that a model is good.
- Agent mode: the lookup tables copy the facts from the case rows, so the labels are the same in agent mode and single-shot mode. The merchant risk level is extra context. The policy has no rule that sends a case to fraud review because of the merchant alone.
- The checker only knows the written rules. On the 40 cases the labels come from the same rules, so agreement there proves little. The hand-labeled holdout is the fairer test, and a real bank would need its own rules file and real cases.
- The two judgment facts come from Ergo. The quote check catches made-up quotes, but not a real quote read the wrong way. Those cases are still decided by the rules and can be missed.
- The tool turn cap (default 6) stops a model that keeps calling tools. A case that goes past the cap ends as an error and falls back to human_review.

## Use it for something else

1. Replace `data/policy.md` with your rules. Give each rule a short id, such as `R1`.
2. Replace `data/disputes.csv` with your cases. Keep a `dispute_id` column as the case id. An optional `label` column enables scoring. Every other column is shown to the model and copied to the export.
3. If your outcomes differ, pass them with `--decisions`. For a different role, pass `--system`. Example:

```bash
dispute-triage run --input data/refunds.csv --policy data/refund_policy.md \
  --decisions approve,ask_for_receipt,send_to_person \
  --system "You triage refund requests at a shop. Follow the policy exactly. Reply with ONE JSON object and nothing else."
```

The same pipeline then gives you the report, the review queue and the Quick export.

## Policy rules config

The rules P1 to P9 and their order are written in `data/policy_rules.yaml`. `src/dispute_triage/policy_engine.py` reads that file, so a policy change is a YAML edit, not a code change. The checker runs the engine after every decision (see [Policy checker](#policy-checker-and-judgment-facts)).

The file has two top level keys:

- `rules`: one entry per rule, with `id`, `description`, `outcome` and `conditions`.
- `order`: the rule ids in the order they are applied. The first rule whose conditions are all true decides the case. This is the "Rule order" section of `data/policy.md`.

A condition is `{fact: <name>, op: <operator>, value: <value>}`. A fact is a column of the cases CSV or one of the judgment facts `same_order_duplicate` and `signed_delivery_proof`. All conditions of a rule must be true. A rule with no conditions always matches, so it is the default (P7).

| Operator | Meaning |
| --- | --- |
| `eq`, `ne` | text is equal or not equal, ignoring upper and lower case |
| `lt`, `lte`, `gt`, `gte` | number comparison |
| `in`, `not_in` | the fact is, or is not, one of a list of values |

Example, P2:

```yaml
  - id: P2
    description: "Small amounts: if the amount is under 100 USD and the customer has 0 prior disputes in the last 90 days, issue auto_credit."
    outcome: auto_credit
    conditions:
      - {fact: amount_usd, op: lt, value: 100}
      - {fact: prior_disputes_90d, op: eq, value: 0}
```

The engine has three functions:

- `load_rules()` reads and checks the file. A bad file raises `PolicyConfigError` with a message that names the problem.
- `decide(facts, rules)` returns the decision, the rule that decided, and every rule that matched.
- `check(model_decision, facts, rules)` compares a model decision with the rules. If they agree the route is `accept`. If not, the route is `human_review`.

### How to change a rule or add one

Follow test-driven development, so the tests come from the policy text and not from the code:

1. Update the policy text in `data/policy.md` first, or write the new text.
2. Write tests in `tests/test_policy_engine.py` from that text alone: the normal case, the edge values (for example 99.99 vs 100) and cases where the rule clashes with other rules. Commit the tests while they fail.
3. Change `data/policy_rules.yaml`: the rule, and `order` if the order changes. Do not edit the tests to make them pass.
4. Run all tests with `python -m pytest -q`. Old tests must still pass, because a new rule can change how older rules apply.
5. A person reviews the change before it is used.

## Repo layout

```text
src/dispute_triage/
  cli.py        commands and flags
  triage.py     prompt, call, validate, one repair retry
  agent.py      agent mode: the Converse tool loop
  facts.py      judgment fact extraction and the quote check
  checker.py    policy check after each decision, with one retry
  policy_engine.py  reads data/policy_rules.yaml and decides a case
  raw_log.py    raw model reply log
  backends.py   Bedrock (Converse API) and the offline mock
  schema.py     output schema and validator
  evaluate.py   metrics and the Markdown report
  export.py     Quick export, review queue, manifests, S3 upload
  dashboard.py  run loading, metrics, charts and PNG export
  dashboard_html.py  the offline HTML page
  ui_core.py    pure helpers for the app: filters, case form, what-if, compare
  live.py       one live case through the real pipeline
  webapp/       the Streamlit pages, charts and styles
  theme.py      one palette and font stack for the page, charts and PDF
  quickpack.py  two-file Quick pack (xlsx + pdf)
  mcp_server.py local MCP server for the Quick desktop app
  quickconnect.py  MCP config for the Quick desktop app
  pricing.py    list prices
  config.py     defaults and environment variables
  datagen.py    synthetic cases    labels.py  rule-based labels
data/           policy.md, policy_rules.yaml, disputes.csv (synthetic, 40 labeled rows), holdout/ (34 hand-labeled rows)
app/            triage_app.py, the file that streamlit run opens
docs/           app.md, aws-setup.md, quick-setup.md, quick-prompts.md
examples/       a mock run
tests/          pytest, with a mocked Bedrock client
```

## Troubleshooting

| Message | What to check |
| --- | --- |
| `AccessDeniedException` | The IAM policy. Both Regions' foundation model ARNs and the inference profile ARN must be listed |
| `ResourceNotFoundException` or `ValidationException` | `--model-id` and `--region`. Ergo is only callable through `us.amazon.ergo-1.0` or `global.amazon.ergo-1.0` |
| `No AWS credentials found` | Run `aws login`, or set credentials another way |
| `Missing Dependency: ... botocore[crt]` | `aws login` credentials need the CRT extra. Run `pip install "boto3[crt]"` (this repo already asks for it), then `aws login --profile <name>` and `export AWS_PROFILE=<name>` |
| `ExpiredTokenException` | Run `aws login` again |
| `S3 upload failed` | The bucket name, its Region, and `s3:PutObject` on the prefix |

## License

MIT. See [LICENSE](LICENSE).
