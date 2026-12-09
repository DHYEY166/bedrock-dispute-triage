# Amazon Quick setup

Ergo decides. People supervise in Amazon Quick.

This guide connects the triage output to AWS Quick. The CLI writes a folder layout that Quick can read (see the README, "Export for Amazon Quick"). You then build a dashboard, a Space with a chat agent, and a review step for low confidence cases.

Names to know. AWS Quick is the product. Older docs and blog posts call it Amazon Quick Suite. Amazon Quick Sight is now a feature inside Quick. The menu labels in the console and in the docs differ a little between account types and over time. Where I know of two labels, I list both. Use the one you see.

## 1. Pick the path that matches your Quick account

What you can use depends on how the Quick account was created. This table comes from the AWS Quick docs.

| Feature | Free, Plus, Max account (sign up at aws.com/quick) | Enterprise account (created in the AWS Console) |
| --- | --- | --- |
| Chat, chat agents, Spaces, Flows, Research | Yes | Yes |
| Upload files into a Space (CSV, MD, JSON and more) | Yes | Yes |
| Quick Sight dashboards and analytics | No. Enterprise only | Yes |
| Read S3 directly (Quick Sight datasets, S3 knowledge base) | No. Enterprise only | Yes |
| Quick Automate | No. Enterprise only | Yes |

Path A works on any account. You upload the exported files by hand. Path B needs an Enterprise account. It reads the export straight from S3 and adds the dashboard.

A new Enterprise subscription starts with a free 30 day trial for up to 25 users. After 30 days, an account with an AWS account starts being billed. Read the current pricing page before you subscribe: https://aws.amazon.com/quick/pricing/

## 2. What the export contains

After `dispute-triage run` you have this folder (locally under `out/export/`, and in S3 if you used `--s3-bucket`):

```text
dispute-triage/
  results/run_id=<RUN_ID>/results.csv            one row per case
  review_queue/run_id=<RUN_ID>/review_queue.csv  cases a person should check
  summaries/run_id=<RUN_ID>/run_summary.json     totals for the run
  manifests/results_manifest.json                Quick Sight manifest for results/
  manifests/review_queue_manifest.json           Quick Sight manifest for review_queue/
  policy/policy.md                               the policy the model was given
```

Why it looks like this:

- A Quick Sight manifest points at a folder. Every file in one manifest must have the same format and the same columns. So each kind of file has its own folder.
- The files are UTF-8 CSV without a byte order mark. Quick Sight does not support UTF-8 with a BOM.
- Each run adds a new file. One dataset reads all runs, and `run_id` and `run_timestamp` tell them apart.
- If no case was flagged, no review queue file is written for that run.

Columns in `results.csv` (the case columns come from your input CSV):

| Column | Meaning |
| --- | --- |
| run_id, run_timestamp | Which run, and when (UTC, ISO 8601) |
| backend, model_id | `bedrock` and the profile ID. Mock runs say `mock` |
| dispute_id and the other case columns | The case as given |
| decision, confidence, policy_clause, reason, missing_info | The model output |
| label | The synthetic answer, if the input had one |
| is_correct | 1 if decision equals label, 0 if not, blank if no label |
| valid_json, repaired, attempts | Output checks. `repaired` is 1 if the retry was used |
| input_tokens, output_tokens, cost_usd, latency_ms | Per case, including the retry |
| needs_review, review_reason | 1 and why (`low_confidence`, `invalid_output`) |

The review threshold is `--review-threshold` (default 0.7). A case goes to the queue if its confidence is below the threshold, or if its output was invalid after the retry.

Never load mock runs into a shared dashboard. The CLI refuses to upload them. If you copy local mock files by hand, filter them out with `backend`.

## 3. Path A: Spaces and a chat agent (any Quick account)

### 3.1 Sign up

1. Go to https://aws.com/quick and choose **Sign up for free**.
2. Enter your email and name, verify the email, and finish. New accounts get 30 days of Plus at no cost.

### 3.2 Create a Space

1. In Quick, choose **Spaces** in the left navigation, then **Create space**.
2. Enter a name, for example `Dispute Ops`, and a short description.
3. Choose **Add knowledge**, then **File uploads**.
4. Upload these files from your run:
   - `policy/policy.md`
   - `results/run_id=.../results.csv`
   - `review_queue/run_id=.../review_queue.csv` (if it exists)
   - `summaries/run_id=.../run_summary.json` (optional)
5. Wait until each file shows **Ready**. **Text ready** means the text can be queried but images and tables are still processing.

Space files are a copy. When you do a new run, upload the new files and remove the old ones, or the agent will mix runs.

Limits from the docs: .csv, .md and .json are supported file types. Uploads are limited to 50 MB for these types. A Space can hold up to 10,000 files.

### 3.3 Create a chat agent for the supervisor

The docs show two menu paths. Use the one you see.

- Chat agents path: choose **Chat agents** in the left navigation, then **Create chat agent**, then **Skip** to open the builder.
- Agents path: choose **Customize**, then the **Agents** tab, then **Create**, then **From chat**.

Then:

1. Set the name to `Dispute supervisor`.
2. Paste the instructions below into **Instructions**.
3. Under the knowledge sources (the **Capabilities** tab in the Agents path), link the `Dispute Ops` Space.
4. Test it in chat, then publish it (**Launch chat agent** or **Publish**, depending on the screen).

Instructions to paste:

```text
You help a human supervisor review card dispute decisions that an AI model made.
The data is synthetic. It is a demo for a fictional bank.

Sources:
- policy.md is the rulebook. Cite the clause ids (P1 to P9) when you explain.
- results.csv has one row per case with the model decision, confidence, reason, label, tokens, cost and latency.
- review_queue.csv lists the cases flagged for a person.

Rules:
- Only use the files in the Space. Never invent a case, a number or a clause.
- When you give counts, say which file and which run_id you used.
- If a question needs data you do not have, say so.
- When asked to review a case, give: the case id, the model decision, the clause it cited, whether the policy supports that decision, and what is missing. Say "I agree" or "I disagree" and why.
- You advise. The human makes the final call. Do not say a case is approved or denied.
```

Starter prompts are in [quick-prompts.md](quick-prompts.md).

### 3.4 The review step

1. Ask the agent: "List the cases in the review queue, highest amount first."
2. For each case, ask: "Review D-1xxx against the policy. Do you agree with the model decision?"
3. Open the case row in `results.csv` and check the agent against the policy yourself.
4. Record your decision in your own system. This repo does not write reviewer decisions back.

### 3.5 Optional: a Flow for a daily review brief

Flows are multi-step workflows that you describe in chat. A flow can take a file as an input.

1. Choose **Customize**, then **Flows**, then **Create**.
2. Describe it in chat, for example: "Take a review queue CSV as input. Count the cases by review reason. List the five highest amounts. Write a short brief for the team lead."
3. Review the flow Quick builds, refine it in chat, and test it. A test run takes real actions, so read the steps first.
4. Publish it when you are happy.

## 4. Path B: Enterprise account, S3 and a dashboard

### 4.1 Create the Quick account in the AWS Console

1. Sign in to the AWS Management Console and open Quick (under **Analytics**, or search for Quick).
2. Enter a unique account name and a notification email.
3. Choose the Region for your initial SPICE storage. Use us-east-1 to keep it simple.
4. Choose an authentication method, review, and choose **Create account**.
5. Choose **Go to Quick** when it finishes.

The person who signs up needs the right IAM permissions. See "IAM policy examples for Quick" in the docs if the sign-up is blocked.

### 4.2 Let Quick read your bucket

1. In Quick, open your profile menu and choose **Manage account** (some docs say **Manage Quick Sight**).
2. Choose **Permissions**, then **AWS resources** (some docs say **Security & permissions**, then **Manage** under Quick Sight access to AWS services).
3. Select **Amazon S3**, then **Select S3 buckets**.
4. Tick your bucket, then **Finish** and **Save**.

This lets the Quick service role read the bucket. If Quick later says it cannot read the files, this is the first place to look. If the bucket uses a KMS key, the Quick service role also needs kms:Decrypt on the key (see the S3 administrator setup page in the docs).

### 4.3 Create a dataset from the manifest

The manifest in the export has your bucket name only if you ran with `--s3-bucket`. Check that `manifests/results_manifest.json` shows `s3://<your bucket>/dispute-triage/results/`.

1. On the Quick start page, choose **Data**.
2. Choose **Create**, then **New dataset**.
3. Choose the Amazon S3 icon, then **Next**.
4. Enter a **Data source name**, for example `dispute-triage-results`.
5. For the manifest, choose **URL** and enter the S3 URL of `manifests/results_manifest.json` (copy it from the S3 console object properties). Or choose **Upload** and pick the local file.
6. Choose **Connect**.
7. Choose **Edit/Preview data**. Check these field types:
   - `run_timestamp` is a Date.
   - `confidence`, `cost_usd`, `latency_ms`, `is_correct`, `needs_review`, `input_tokens`, `output_tokens` are numbers.
   Fix any that are wrong.
8. Save and publish the dataset. S3 data is imported into SPICE.

You need an Author or Admin role in Quick to create datasets and dashboards.

To pick up a new run: open the dataset, choose the **Refresh** tab, then **Refresh now**, keep **Full refresh**, and choose **Existing manifest**. You can also set a refresh schedule on the same tab.

### 4.4 Build the dashboard

Create an analysis from the dataset, then add these visuals. Use a filter on `backend` to exclude `mock`. Use a filter on `run_id` to look at one run.

| Visual | Type | Fields | What it shows |
| --- | --- | --- | --- |
| Accuracy | KPI | is_correct, aggregate: Average | Share of labeled cases where the model matched the label |
| Total cost | KPI | cost_usd, aggregate: Sum | List price cost for the filtered runs |
| Cost per run | Bar chart | X: run_id. Value: cost_usd, Sum | Cost trend between runs |
| Routing mix | Donut or pie chart | Group: decision. Value: dispute_id, Count | How cases were routed |
| Confusion matrix | Pivot table | Rows: label. Columns: decision. Value: dispute_id, Count | Where the model disagrees with the label |
| Latency | KPI | latency_ms, aggregate: Average | Average time per case |
| Review queue | Table | dispute_id, amount_usd, decision, confidence, policy_clause, review_reason. Filter: needs_review equals 1 | The cases a person should check |

To publish:

1. Choose **Share**, then **Publish dashboard**.
2. Enter a name, for example `Dispute triage supervision`, and choose **Publish dashboard**.
3. Optionally share it with other users in your Quick account.

Quick Sight also lets you create a Topic for natural language questions on the dataset. That needs an Author Pro role. It is optional.

### 4.5 Ground a Space and agent in the dashboard and the policy

1. Create the Space as in 3.2. Upload `policy/policy.md`.
2. In **Add knowledge**, also add the published dashboard.
3. Create the chat agent as in 3.3 and link this Space.

Optional, Enterprise only: an S3 knowledge base can index files in your bucket instead of manual uploads. It needs the bucket access from 4.2 and the Enterprise subscription. Point it at the `policy/` and `review_queue/` prefixes. Prefix filters are case-sensitive. Decide about document-level access control lists before you create it, because you cannot change that later.

### 4.6 The review step

Same as 3.4. The dashboard table gives the supervisor the list. The agent explains each case against the policy. The supervisor decides.

## 5. What to screenshot for a blog post

- The dashboard with accuracy, routing mix and cost.
- The confusion matrix pivot table.
- The agent explaining one review queue case with a policy clause.
- The same agent after a second run, when you ask why accuracy changed.

## 6. Not covered, on purpose

I could not confirm these in the AWS docs, so I left them out. Do not claim them without checking.

- Writing reviewer decisions back from Quick to S3 or to a case system.
- Parquet files in Quick Sight. The Quick Sight docs list CSV, TSV, JSON and XLSX for file data, so this repo exports CSV.
- Quick Automate calling Ergo through a Bedrock connector. The docs describe custom agents in Quick Automate, but this repo does not test it, and Quick Automate is Enterprise only.
- Quick Research on this data.
- Exact prices for Quick Enterprise. Read the pricing page.

## Sources

- What is AWS Quick: https://docs.aws.amazon.com/quick/latest/userguide/what-is.html
- Plans and which features need Enterprise: https://docs.aws.amazon.com/quick/latest/userguide/standalone-plans.html
- Signing up at aws.com/quick: https://docs.aws.amazon.com/quick/latest/userguide/standalone-signup.html
- Signing up through the AWS Console: https://docs.aws.amazon.com/quick/latest/userguide/signing-up.html
- Spaces (file types, limits): https://docs.aws.amazon.com/quick/latest/userguide/working-with-spaces.html
- Creating a space: https://docs.aws.amazon.com/quick/latest/userguide/creating-spaces.html
- Create and configure agents: https://docs.aws.amazon.com/quick/latest/userguide/custom-agents.html
- Create a chat agent walkthrough (Spaces and Chat agents menus): https://aws.amazon.com/blogs/machine-learning/build-an-enterprise-observability-solution-for-amazon-quick/
- Flows: https://docs.aws.amazon.com/quick/latest/userguide/working-with-flows.html
- Creating Amazon S3 datasets: https://docs.aws.amazon.com/quick/latest/userguide/create-a-data-set-s3-procedure.html
- Manifest file format: https://docs.aws.amazon.com/quick/latest/userguide/supported-manifest-file-format.html
- Supported data sources and file formats: https://docs.aws.amazon.com/quick/latest/userguide/supported-data-sources.html
- Refreshing SPICE data: https://docs.aws.amazon.com/quick/latest/userguide/refreshing-imported-data.html
- Authorize Quick Sight to read S3 buckets: https://repost.aws/knowledge-center/quick-sight-access-issues-s3
- Publish a dashboard: https://aws.amazon.com/blogs/big-data/power-operational-insights-with-amazon-quicksight/
- Quick Sight user roles: https://docs.aws.amazon.com/quicksight/latest/APIReference/API_RegisterUser.html
- Amazon S3 integration and knowledge bases: https://docs.aws.amazon.com/quick/latest/userguide/s3-integration.html
- S3 administrator setup (bucket access, KMS): https://docs.aws.amazon.com/quick/latest/userguide/s3-admin-setup.html
- Data source quotas: https://docs.aws.amazon.com/quick/latest/userguide/data-source-limits.html
- Quick pricing: https://aws.amazon.com/quick/pricing/
