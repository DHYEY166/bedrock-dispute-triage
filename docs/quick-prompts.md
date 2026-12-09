# Prompts for the Amazon Quick agent

Use these in the `Dispute supervisor` chat agent from [quick-setup.md](quick-setup.md), after you upload a run into the Space. The data is synthetic.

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
