# The interactive app

This guide covers the four pages, the two modes of Try a case, and what live mode costs.

All cases in the app are synthetic. The bank, the customers and the merchants are made up.

## Start it

```bash
pip install -e ".[ui]"
dispute-triage run --mock        # makes out/ with a mock run
dispute-triage app               # http://localhost:8501
```

You can also run `streamlit run app/triage_app.py`. Use `--export-dir` to point at another folder of runs, `--data-dir` for another data folder, and `--port` for another port. The sidebar has a Runs folder box that does the same thing while the app is open.

The app reads the files that `dispute-triage run` writes. It never changes them.

## Overview

Pick a run from the list. The run header, the key numbers and the three charts come from the same files as the HTML dashboard.

- Click a bar in Decisions to filter the table by model decision.
- Click a square in the confusion matrix to filter by label and model decision.
- Click a bar in Rules to filter by the rule that decided the case.
- Use the boxes under Cases to filter further, or type in Search. Clear filters resets everything.

Open a case to see its facts, the extracted judgment facts with their quotes and whether each quote was verified, the rule path, the model answer and the checker result.

A run from `--mock` shows a MOCK banner. Mock results come from a small script, not from Amazon Ergo.

## Try a case

Pick a case from the data or start from a blank one, then edit the facts in the form.

### Rules only

Rules only is free and makes no AWS calls. You set the two judgment facts yourself (same order duplicate and signed delivery proof). The page shows a vertical trace of the rules in the order the engine applies them. Each step is one of three states:

- pass: the rule matched and decided the case. It is highlighted.
- fail: the rule was checked and did not match. The condition that failed is shown with the actual value.
- skip: an earlier rule already decided, so this rule was not needed. It says if it would also have matched.

The trace comes from the same engine that the pipeline and the checker use, so it cannot drift from them.

Under the trace, What if lets you change one fact and see the new decision and which rule took over. A list shows every single change that would give a different decision.

### Live Ergo

Live Ergo sends the case to Amazon Ergo (`us.amazon.ergo-1.0`) on Amazon Bedrock in us-east-1. It runs the real pipeline for that one case: Ergo reads the judgment facts and quotes the text that backs each one, the code checks the quotes, Ergo decides, and the checker compares the decision with the rules. If they disagree, Ergo gets one retry. The retry shows the facts but does not tell Ergo what the rules decided, so Ergo has to check the policy itself. You see the extracted facts, the quotes highlighted in the narrative, the quote check, the decision, the checker verdict and any retry, plus cost and latency.

Live mode needs two things:

1. `AWS_PROFILE` set in the terminal that starts the app.
2. Access to the Ergo model in us-east-1.

```bash
aws login --profile YOUR_PROFILE
export AWS_PROFILE=YOUR_PROFILE
dispute-triage app
```

Without them the page shows these steps and the Run on Ergo button stays off. Nothing calls AWS until you press the button. Each press is a few model calls at list price, so it is cheap, but it is not free.

Live mode uses a single prompt that holds your edited case. The lookup tool mode is not used here, because the tools read the saved tables and would ignore your edits.

## Policy explorer

The rules from `data/policy_rules.yaml`, in the order the engine applies them, each with a plain description, its conditions and an example case from the data that the rule decides. Rules that depend on judgment facts show which values were assumed for the example. Open in the playground loads the example into Try a case.

## Run compare

Pick two runs, for example tools on against tools off. You get the cases in both, how many have the same decision, how many differ, and a side by side table of accuracy, cost, latency and cases to review. Click a square in the grid to list the cases that moved from one decision to another. Two runs with no shared cases, such as the original set and the holdout set, only show the side by side table.

## Notes

- The colors and the font match the HTML dashboard. They come from `theme.py`, and `.streamlit/config.toml` has the same values.
- Nothing in the app is tied to a case id. Examples are found by running the rules over the data.
