# Amazon Quick setup

Ergo decides. People supervise in Amazon Quick.

This guide connects the triage results to AWS Quick (older name: Amazon Quick Suite). There are three ways. Pick one.

| Path | One line | Needs |
| --- | --- | --- |
| **1. Free plan + desktop app** (main path) | Run `dispute-triage quick-connect`, add the config in the Quick desktop app, and Quick can read the results and start Ergo runs. No drag and drop. | The Quick desktop app |
| **2. Web only** (fallback) | Drag the two-file Quick pack into a Quick Space or chat. | Any Quick account in the browser |
| **3. Console Quick** (advanced, optional) | Upload the export to S3 and connect the bucket to Quick. | A Quick account created in the AWS Console with an Enterprise subscription |

Menu labels differ a little between account types and over time. Where the docs use two labels, both are listed. Use the one you see.

## Which files the tool writes

After `dispute-triage run` you have these under `out/`:

```text
out/
  results.csv                              one row per case
  eval_report.md                           accuracy, confusion matrix, cost
  export/                                  the Quick export
    results/run_id=<RUN_ID>/results.csv
    review_queue/run_id=<RUN_ID>/review_queue.csv
    summaries/run_id=<RUN_ID>/run_summary.json
    policy/policy.md
    manifests/                             only with --s3-bucket (Path 3)
  dashboard/
    dashboard.html                         offline dashboard, opens in a browser
    png/*.png                              PNG copies of the key charts
  quick_pack/run_id=<RUN_ID>/              the two-file pack (Path 2)
    quick_pack.xlsx                        sheets: Results, Review queue, Summary, Policy
    dashboard.pdf                          the dashboard as a PDF
```

- Path 1 reads `out/export/` through a small local MCP server. You do not move files.
- Path 2 uses the two files in `out/quick_pack/run_id=<RUN_ID>/`.
- Path 3 uses `out/export/` in S3, including the manifests.

To rebuild the dashboard and the pack from runs you already have, run `dispute-triage dashboard`.

Mock runs are marked MOCK in the files. They come from a rule script, not from Ergo. Use them to test the setup, not to quote results.

---

## Path 1. Free plan + desktop app (main path)

### Who it is for

You use the Quick desktop app on your own computer. You want Quick to read the triage results directly, and to start new runs, without uploading files by hand.

### Prerequisites

- This repo is installed in a virtual environment (`pip install -e ".[dev]"`), from the same terminal you will use for `quick-connect`.
- At least one run exists. `dispute-triage run --mock` is enough to test.
- The AWS Quick desktop app is installed and you are signed in. Requirements from the docs: macOS 12 or later on Apple Silicon, or Windows 10 64-bit or later. Download links are on the desktop getting started page (see Sources).
- A Quick account. See the note on plans below.

**Note on plans.** The AWS Quick pricing page lists "Quick on your desktop" for the Free plan. The desktop FAQ says the desktop app is available on Plus, Professional and Enterprise, and that new sign-ups get 30 days of Plus. The two pages do not agree, so check your plan before you rely on it: in Quick, choose your username, then **Manage account**, then **Plan and billing**.

### Steps

1. Make a run, if you have none:

   ```bash
   dispute-triage run --mock
   ```

2. Build the connector config:

   ```bash
   dispute-triage quick-connect --write out/quick-mcp-config.json
   ```

   The command prints a JSON config with absolute paths, copies it to the clipboard if a clipboard tool is found (`pbcopy`, `clip`, `wl-copy`, `xclip` or `xsel`), and saves it to `out/quick-mcp-config.json`. It does not change any Quick settings. The config looks like this. An example with placeholder paths is in [quick-mcp-config.example.json](quick-mcp-config.example.json). Use quick-connect to get yours with real paths.

   ```json
   {
     "mcpServers": {
       "dispute-triage": {
         "command": "/absolute/path/to/.venv/bin/python",
         "args": ["-m", "dispute_triage.mcp_server"],
         "env": {
           "DISPUTE_TRIAGE_EXPORT_DIR": "/absolute/path/to/repo/out/export",
           "DISPUTE_TRIAGE_CASES": "/absolute/path/to/repo/data/disputes.csv",
           "DISPUTE_TRIAGE_POLICY": "/absolute/path/to/repo/data/policy.md"
         }
       }
     }
   }
   ```

3. In the Quick desktop app, go to **Customize**, then the **Connectors** tab. Choose **Create**. The **Add MCP** dialog opens with three connection type tabs: **Local**, **Import** and **Remote**. The Remote tab is for hosted servers and is not used here.

4. Add the server. Pick one way, in this order.

   - **Main path: Local, then Paste JSON.** Choose the **Local** tab and click **Paste JSON**. Paste the config (quick-connect already copied it to your clipboard). Check that **Name** is `dispute-triage`. Set **Timeout (seconds)** to **60**, because the server loads chart libraries when it starts and can be slow the first time. Click **Test connection**, then **Add MCP**.
   - **Alternative: Import.** Choose the **Import** tab. In **Config file path**, enter the absolute path of `out/quick-mcp-config.json`.
   - **Last resort: Local fields by hand.** Choose **Local** and fill in the fields from the JSON:
     - **Name**: `dispute-triage`
     - **Command**: the `command` value (the Python in your virtual environment)
     - **Arguments**: `-m dispute_triage.mcp_server`
     - **Environment variables**: choose **+ Add variable** and add each variable from the JSON with its value
     - **Timeout (seconds)**: 60

### Live runs from Quick and your AWS profile

For live runs (`run_triage` with `mock=false`) the MCP server needs your AWS credentials. Quick starts the server on its own, so the server does not see the `export AWS_PROFILE=...` you typed in a terminal. Put the profile name in the config:

```bash
export AWS_PROFILE=cb-builder
dispute-triage quick-connect --write out/quick-mcp-config.json
```

If `AWS_PROFILE`, `AWS_REGION` or `AWS_DEFAULT_REGION` is set in your shell, quick-connect copies it into the `env` block of the config. You can also pass `--profile cb-builder`. Only the profile name and Region name are copied, never keys or tokens. After you change the config, add the connector again in Quick (Paste JSON).

The `aws login` session of a profile lasts up to 12 hours. If Quick live runs fail with credential errors, rerun `aws login --profile cb-builder` in a terminal.

### The tools

The server gives Quick these tools:

| Tool | What it does |
| --- | --- |
| `get_latest_run_summary` | Accuracy, JSON validity, review queue size, cost and latency of the latest run |
| `list_runs` | All runs in the export folder |
| `list_review_queue` | Cases flagged for a person (low confidence or invalid output). Optional `run_id` and `limit` |
| `get_case` | One case by id, for example D-1001 |
| `explain_case` | The case, the model decision, and the policy rules that matched, in rule order |
| `get_policy` | The full policy text, including the rule order |
| `run_triage` | Starts a new run. `limit` (default 3, capped at 50). `mock` is true by default. `mock=false` calls Ergo and costs money |
| `get_tool_trace` | The lookup tools the model called for each case, with their input and result. Optional `case_id` and `run_id` |
| `get_transaction` | One synthetic transaction by id, for example T-1001 |
| `get_dispute_history` | A customer's earlier synthetic disputes and outcomes over 12 months, for example C-123 |
| `get_merchant_profile` | One synthetic merchant profile by id, for example M-001 |

All tools only read, except `run_triage`, which writes a new run.

### Check it worked

Ask in the Quick desktop chat:

```text
Use the dispute-triage tools. Summarize the latest run.
```

You should see the run id, the number of cases, accuracy and the review queue size. Compare them with `out/eval_report.md`. If they match, the connection works.

You can also test the server without Quick:

```bash
dispute-triage mcp
```

It waits for input on standard input. That is normal. Press Ctrl+C to stop.

### Example prompts

```text
List the review queue for the latest run, highest amount first.
Explain case D-1005. Which policy rule decided it?
Which cases in the review queue did the model route differently from the label?
Show me the policy rule order.
Start a mock triage run with 5 cases and summarize it.
```

More prompts are in [quick-prompts.md](quick-prompts.md).

Before a live run from chat (`mock=false`), make sure your AWS credentials work in the terminal, and remember that it costs money. Start with a small limit.

### Optional: let Quick index the local output folder

The desktop app can give Quick access to a folder on your computer. This is optional. The connector already reads the results.

1. In the desktop app, open **Customize**, then the **Knowledge** tab, and add the folder, for example the repo's `out/` folder.
2. Choose the folder to open its details pane, then the **Settings** tab.
3. Turn on **Allow full file context for enhanced searching** if you also want to search these files from the web. This uploads the folder's files to a Space in your Quick account. Leave it off to keep the files on your computer only.
4. To pick up new files now, choose **Sync now** on the **Details** tab.

### Troubleshooting

| Problem | What to check |
| --- | --- |
| Quick cannot start the server | The **Command** must be the Python in the virtual environment where the repo is installed. Test it in a terminal: `<command> -m dispute_triage.mcp_server` should wait, not fail |
| `No module named dispute_triage` | Install the repo in that environment: `pip install -e .` |
| Tools answer "no runs" | Run `dispute-triage run --mock` once. Check that `DISPUTE_TRIAGE_EXPORT_DIR` points at `out/export` |
| Server times out | Raise **Timeout (seconds)** in the connector (5 to 300, default 30) |
| Import finds nothing | Check the config file path. It must be the absolute path of a JSON file with an `mcpServers` object |
| The desktop app is not in your plan | See the note on plans above. Use Path 2 |

The docs list these checks for local MCP servers: verify the command and that the executable is installed, check argument formatting, raise the timeout, and verify environment variables.

---

## Path 2. Web only (fallback)

### Who it is for

You use Quick in the browser and do not have the desktop app. You upload files by hand.

### Prerequisites

- A Quick account. Sign up at https://aws.com/quick.
- A run. `dispute-triage run --mock` or a live run.

### Steps

1. Make the run and the pack:

   ```bash
   dispute-triage run --mock
   ```

   At the end the tool prints `Quick pack: out/quick_pack/run_id=<RUN_ID>`. Add `--open` to open that folder and the Quick page.

2. Open the pack folder. It has exactly two files:
   - `quick_pack.xlsx`: sheets Results, Review queue, Summary and Policy
   - `dashboard.pdf`: the dashboard as a PDF

3. Put them in a Space:
   1. In Quick, choose **Spaces** in the left navigation, then **Create space**.
   2. Enter a name, for example `Dispute Ops`.
   3. Choose **Add knowledge**, then **File uploads**.
   4. Add `quick_pack.xlsx` and `dashboard.pdf`.
   5. Wait until each file shows **Ready**. **Text ready** means the text can be queried but images and tables are still processing.

   Or drop them into a chat: when you start a new conversation, upload files or drag and drop them into the conversation. A chat is fine for a quick look. A Space keeps the files for later and can be shared.

### Size limits

| Where | Limit |
| --- | --- |
| Space upload | 50 MB for most file types, including XLSX. 500 MB for PDF, Word and PowerPoint |
| Chat attachment, spreadsheet (.csv, .xls, .xlsx) | 10 MB |
| Chat attachment, other supported formats | 50 MB |
| Chat | Up to 20 files at one time |

The pack files are small (the mock pack is well under 1 MB), so both limits are fine for this demo.

### Check it worked

Open the Space and ask:

```text
How many cases are in the review queue? List them.
```

Compare the answer with the Review queue sheet in `quick_pack.xlsx`.

### Example prompts

```text
Summarize the Summary sheet. What is the accuracy?
Which policy clauses are cited most often in the Results sheet?
Review D-1005 against the Policy sheet. Do you agree with the decision?
```

### Troubleshooting

| Problem | What to check |
| --- | --- |
| File rejected | File type and size. XLSX and PDF are supported in Spaces |
| Answers mix old and new runs | A Space keeps a copy of what you uploaded. Remove old packs after a new run |
| Numbers look wrong | The file may still be processing. Wait for **Ready** |

---

## Path 3. Console Quick, connect S3 (advanced, optional)

### Who it is for

Your Quick account was created in the AWS Console and has an Enterprise subscription. You want Quick to read the export from S3 without manual uploads, and you may want a Quick Sight dataset.

The docs list an **AWS Quick Enterprise subscription** as a prerequisite for the S3 integration. Personal accounts created at aws.com/quick do not connect S3. Use Path 1 or Path 2 there.

### Prerequisites

- An S3 bucket in the **same Region** as your Quick Region.
- An admin in Quick who can change **Permissions**.
- The export uploaded to S3:

  ```bash
  dispute-triage run --s3-bucket BUCKET
  ```

  This uploads the export under `s3://BUCKET/dispute-triage/` and the Quick pack under `s3://BUCKET/dispute-triage/quick_pack/run_id=<RUN_ID>/`. It also writes the manifests in `out/export/manifests/`. Mock runs are never uploaded.

### Steps

1. **Check the service role permissions.** The Quick service role needs these on the bucket:
   - `s3:GetObject`
   - `s3:ListBucket`
   - `s3:GetBucketLocation`
   - `s3:GetObjectVersion`
   - `s3:ListBucketVersions`

   If the bucket uses a KMS key, the role also needs `kms:Decrypt` and `kms:DescribeKey` on the key.

2. **Let Quick use the bucket.** In the Quick admin console, under **Permissions**, choose **AWS resources**. Under **Allow access and autodiscovery for these resources**, select **Amazon S3**. Choose **Select S3 buckets**, tick your bucket, and choose **Finish**.

3. **Create the knowledge base.**
   1. In the Quick console, choose **Knowledge**.
   2. Under **Amazon S3**, choose **Add** (the plus button).
   3. On **Connect S3 bucket**, choose **+ Add account** to connect a new bucket. Set **S3 bucket location** to **Quick Suite instance account**, and enter the **S3 bucket URL**.
   4. Choose **Next**. Quick validates the connection.
   5. On **Create knowledge base**, enter a name. Under **Content**, choose **Add specific content** and enter the prefixes you want, for example `dispute-triage/results/`, `dispute-triage/review_queue/` and `dispute-triage/policy/`. Prefix filters are case-sensitive.
   6. Choose **Create**. The data sync starts automatically. Decide about document-level ACLs before you create it, because you cannot change that later.

4. **Optional: a Quick Sight dataset from the manifest.**
   1. Check that `manifests/results_manifest.json` shows your bucket.
   2. On the Quick start page, choose **Data**, then **Create**, then **New dataset**.
   3. Choose the Amazon S3 icon, then **Next**.
   4. Enter a data source name. For the manifest, choose **URL** and enter the S3 URL of the manifest, or choose **Upload** and pick the local file.
   5. Choose **Connect**, then check the field types in **Edit/Preview data**. Save the dataset.

   Datasets and dashboards are Quick Sight features, which need an Enterprise account.

### Check it worked

Ask Quick a question that needs the files, for example "What does policy clause P3 say?". If it cites the policy, the knowledge base works. To pick up a new run, sync the knowledge base again.

### Troubleshooting

| Problem | What to check |
| --- | --- |
| Access error when connecting the bucket | Step 2, and the five S3 permissions on the service role. The bucket must be in the same Region as Quick |
| Knowledge base has no files | The prefix. Prefix filters are case-sensitive |
| New run not found | Sync the knowledge base, or refresh the dataset |

---

## Not covered, on purpose

- Writing reviewer decisions back from Quick.
- A hosted MCP server for the browser. Quick in the browser connects to remote MCP servers only, which need hosting and sign-in. This was left out on purpose.

## Sources

- Local connectors (desktop, Local and Import): https://docs.aws.amazon.com/quick/latest/userguide/local-connectors.html
- AWS Quick on desktop, getting started (requirements, downloads, sign-in): https://docs.aws.amazon.com/quick/latest/userguide/getting-started-desktop.html
- Desktop troubleshooting (MCP server checks): https://docs.aws.amazon.com/quick/latest/userguide/desktop-troubleshooting.html
- Knowledge and local folder access: https://docs.aws.amazon.com/quick/latest/userguide/knowledge.html
- Plans (Free, Plus, Max, Enterprise): https://docs.aws.amazon.com/quick/latest/userguide/standalone-plans.html
- Pricing: https://aws.amazon.com/quick/pricing/
- Spaces (file types, limits): https://docs.aws.amazon.com/quick/latest/userguide/working-with-spaces.html
- Creating a space: https://docs.aws.amazon.com/quick/latest/userguide/creating-spaces.html
- Chat file uploads (10 MB spreadsheet limit): https://docs.aws.amazon.com/quick/latest/userguide/working-with-chat-desktop.html
- Amazon S3 integration (Enterprise prerequisite): https://docs.aws.amazon.com/quick/latest/userguide/s3-integration.html
- S3 administrator setup (bucket access, IAM permissions): https://docs.aws.amazon.com/quick/latest/userguide/s3-admin-setup.html
- Set up and manage S3 integration (knowledge base steps): https://docs.aws.amazon.com/quick/latest/userguide/s3-setup-manage.html
- Creating Amazon S3 datasets: https://docs.aws.amazon.com/quick/latest/userguide/create-a-data-set-s3-procedure.html
