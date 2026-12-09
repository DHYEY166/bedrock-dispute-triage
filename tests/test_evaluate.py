from dispute_triage.evaluate import INVALID, compute_metrics, percentile, render_report


def row(label, decision, valid="True", cost="0.001", lat="100", **kw):
    r = {"dispute_id": "D", "label": label, "decision": decision, "valid_json": valid,
         "repaired": "False", "input_tokens": "10", "output_tokens": "5",
         "cost_usd": cost, "latency_ms": lat, "backend": "bedrock",
         "model_id": "us.amazon.ergo-1.0", "policy_clause": "P2", "reason": "r"}
    r.update(kw)
    return r


ROWS = [
    row("auto_credit", "auto_credit"),
    row("auto_credit", "request_info"),
    row("human_review", "human_review"),
    row("human_review", "human_review", valid="False"),  # invalid output counts as wrong
]


def test_accuracy_and_validity():
    m = compute_metrics(ROWS)
    assert m["n_labeled"] == 4
    assert m["correct"] == 2
    assert m["accuracy"] == 0.5
    assert m["n_invalid"] == 1
    assert m["valid_rate"] == 0.75


def test_confusion_and_per_class():
    m = compute_metrics(ROWS)
    assert m["confusion"]["auto_credit|request_info"] == 1
    assert m["confusion"][f"human_review|{INVALID}"] == 1
    cls = {c["label"]: c for c in m["per_class"]}
    assert cls["auto_credit"]["recall"] == 0.5
    assert cls["human_review"]["support"] == 2


def test_cost_and_tokens():
    m = compute_metrics(ROWS)
    assert m["input_tokens"] == 40 and m["output_tokens"] == 20
    assert abs(m["cost_total"] - 0.004) < 1e-12


def test_no_cost_when_blank():
    m = compute_metrics([row("auto_credit", "auto_credit", cost="")])
    assert m["cost_total"] is None


def test_percentile():
    assert percentile([], 0.5) is None
    assert percentile([10, 20, 30, 40], 0.5) == 20
    assert percentile([10, 20, 30, 40], 0.95) == 40


def test_report_sections_and_mock_banner():
    text = render_report(compute_metrics(ROWS), "run-1")
    for heading in ["## Summary", "## Per class", "## Confusion matrix", "## Mismatches", "Run id: run-1"]:
        assert heading in text
    assert "MOCK RUN" not in text
    mock = [row("auto_credit", "auto_credit", backend="mock")]
    assert "MOCK RUN" in render_report(compute_metrics(mock))


def test_unlabeled_rows():
    m = compute_metrics([row("", "auto_credit")])
    assert m["accuracy"] is None
    assert "no accuracy" in render_report(m)
