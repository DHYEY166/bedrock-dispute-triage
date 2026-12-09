# Prompts for the Amazon Quick agent

Use these in Quick chat after you connect with one of the three paths in [quick-setup.md](quick-setup.md). With the desktop app connector (Path 1), Quick calls the dispute-triage tools itself. With the Quick pack (Path 2) or S3 (Path 3), it reads the files. The data is synthetic.

## With the desktop app connector (Path 1)

| Prompt | Check it with |
| --- | --- |
| "Use the dispute-triage tools. Summarize the latest run." | `out/eval_report.md` |
| "List the review queue for the latest run, highest amount first." | `review_queue.csv` for that run |
| "Explain case D-1005. Which policy rules matched, and which one decided?" | The rule order in `policy.md` |
| "Show me the policy rule order." | The "Rule order" section in `policy.md` |
| "List all runs. Did accuracy change between them?" | The `run_summary.json` files |
| "Start a mock triage run with 5 cases and summarize it." | The new run appears in `list_runs`. Mock runs cost nothing |

A live run from chat (`mock=false`) calls Ergo and costs money. Start with a small limit.

Quick helps you read the results. It does not replace checking them. Each prompt has a way to check the answer by hand.

## Understand a run

| Prompt | Check it with |
| --- | --- |
| "How many cases went to each decision in run <RUN_ID>? Show a small table." | The "Decision mix" table in `eval_report.md` |
| "What share of labeled cases did the model get right? Which label was hardest?" | The "Per class" table in `eval_report.md` |
| "Show where the model disagreed with the label. Group by label and decision." | The "Confusion matrix" in `eval_report.md` |
| "Which policy clauses are cited most often? What does that say about the queue?" | Count `policy_clause` in `results.csv` |
| "How much did this run cost, and what was the cost per case? How many cases used the repair retry?" | The "Summary" table in `eval_report.md` |

## Supervise the review queue

| Prompt | Check it with |
| --- | --- |
| "List the cases in the review queue, highest amount first. Show dispute_id, amount, decision, confidence and review reason." | Open `review_queue.csv` |
| "Review D-1xxx against the policy. Cite the clause. Do you agree with the model decision? What is missing?" | Read policy.md and the case row yourself |
| "Which flagged cases look like they were routed to the wrong decision under the policy? Explain each in one sentence." | Compare with `label` in `results.csv` |
| "Which flagged cases have a decision of human_review already? Which ones do not?" | Filter `review_queue.csv` by `decision` |

## Brief a team lead

| Prompt | Check it with |
| --- | --- |
| "Write a morning summary for the disputes team lead. Include counts per decision, how many are in the review queue, and what to look at first." | The numbers against `run_summary.json` |
| "What are the three biggest risks in this run? Use only the files in the Space." | Read the cited rows |

## Compare runs (needs two runs in the Space or the dashboard)

| Prompt | Check it with |
| --- | --- |
| "Compare run <RUN_A> and run <RUN_B>. Did accuracy, cost or the review queue size change? Where?" | The two `run_summary.json` files |
| "Accuracy dropped between runs. Which labels got worse? Show examples." | The confusion matrix of each run |

## For the dashboard (Enterprise, Quick Sight)

- Filter the dashboard to one `run_id` and read the accuracy KPI against `eval_report.md`.
- Ask the agent about a chart: "Why is human_review the largest slice?" Then open the table visual and look at the rows.

## Habits that keep this honest

- Name the run id in every question.
- Ask for the clause and the row. Open the row.
- If the agent gives a number you cannot find in a file, treat it as wrong until you can.
