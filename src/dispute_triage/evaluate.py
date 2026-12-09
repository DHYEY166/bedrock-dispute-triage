"""Score results against the label column and write a Markdown report."""
from __future__ import annotations

import csv
import math
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence

from dispute_triage.schema import DECISIONS

INVALID = "(invalid)"


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in {"true", "1", "yes"}


def _num(v: Any) -> Optional[float]:
    if v is None or str(v).strip() == "":
        return None
    try:
        return float(v)
    except ValueError:
        return None


def load_results(path: str) -> List[Dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def select_rows(
    rows: Sequence[Dict[str, Any]], limit: Optional[int] = None, only: Optional[str] = None
) -> List[Dict[str, Any]]:
    out = list(rows)
    if only:
        keep = {x.strip() for x in only.split(",") if x.strip()}
        out = [r for r in out if r.get("dispute_id") in keep]
    if limit:
        out = out[:limit]
    return out


def predicted(row: Dict[str, Any]) -> str:
    """The decision to score. A row with invalid output counts as wrong, not as its fallback."""
    if "valid_json" in row and not _truthy(row["valid_json"]):
        return INVALID
    return str(row["decision"])


def percentile(values: Sequence[float], pct: float) -> Optional[float]:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def compute_metrics(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Metrics for a list of result rows. Works on typed rows or rows read back from CSV."""
    n_rows = len(rows)
    labeled = [r for r in rows if str(r.get("label", "")).strip()]
    correct = sum(predicted(r) == r["label"] for r in labeled)

    ordered_labels = [d for d in DECISIONS if d in {r["label"] for r in labeled} | {predicted(r) for r in labeled}]
    extra = sorted(({r["label"] for r in labeled} | {predicted(r) for r in labeled}) - set(DECISIONS))
    labels = ordered_labels + extra

    confusion: Counter = Counter((r["label"], predicted(r)) for r in labeled)
    per_class = []
    for lab in labels:
        support = sum(1 for r in labeled if r["label"] == lab)
        tp = confusion[(lab, lab)]
        predicted_n = sum(1 for r in labeled if predicted(r) == lab)
        per_class.append({
            "label": lab,
            "support": support,
            "correct": tp,
            "recall": (tp / support) if support else None,
            "precision": (tp / predicted_n) if predicted_n else None,
        })

    valid_flags = [_truthy(r["valid_json"]) for r in rows if "valid_json" in r]
    costs = [c for c in (_num(r.get("cost_usd")) for r in rows) if c is not None]
    latencies = [v for v in (_num(r.get("latency_ms")) for r in rows) if v is not None and v > 0]
    in_tok = sum(int(_num(r.get("input_tokens")) or 0) for r in rows)
    out_tok = sum(int(_num(r.get("output_tokens")) or 0) for r in rows)

    mismatches = [r for r in labeled if predicted(r) != r["label"]]
    return {
        "n_rows": n_rows,
        "n_labeled": len(labeled),
        "correct": correct,
        "accuracy": (correct / len(labeled)) if labeled else None,
        "n_valid": sum(valid_flags),
        "n_invalid": len(valid_flags) - sum(valid_flags),
        "valid_rate": (sum(valid_flags) / len(valid_flags)) if valid_flags else None,
        "n_repaired": sum(_truthy(r.get("repaired", "")) for r in rows),
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_total": sum(costs) if costs else None,
        "cost_rows": len(costs),
        "cost_per_case": (sum(costs) / len(costs)) if costs else None,
        "latency_mean_ms": (sum(latencies) / len(latencies)) if latencies else None,
        "latency_p50_ms": percentile(latencies, 0.50),
        "latency_p95_ms": percentile(latencies, 0.95),
        "labels": labels,
        "confusion": {f"{a}|{b}": n for (a, b), n in confusion.items()},
        "per_class": per_class,
        "decision_mix": dict(Counter(str(r["decision"]) for r in rows)),
        "mismatches": mismatches,
        "backends": sorted({str(r.get("backend", "")) for r in rows if r.get("backend")}),
        "model_ids": sorted({str(r.get("model_id", "")) for r in rows if r.get("model_id")}),
    }


def _pct(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:.0%}"


def _usd(v: Optional[float]) -> str:
    return "n/a" if v is None else f"${v:.4f}"


def _ms(v: Optional[float]) -> str:
    return "n/a" if v is None else f"{v:,.0f} ms"


def _cell(text: Any) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def render_report(m: Dict[str, Any], run_id: str = "") -> str:
    lines: List[str] = ["# Dispute triage eval report", ""]
    is_mock = "mock" in m["backends"]
    if is_mock:
        lines += [
            "> **MOCK RUN.** These results come from a simple rule script, not from Amazon Ergo. "
            "They only prove the file plumbing works. Do not quote them as model results.",
            "",
        ]
    if run_id:
        lines += [f"Run id: {run_id}", ""]
    lines += [f"Backend: {', '.join(m['backends']) or 'unknown'}  ", f"Model: {', '.join(m['model_ids']) or 'unknown'}", ""]

    lines += ["## Summary", "", "| Metric | Value |", "| --- | --- |"]
    lines += [f"| Rows | {m['n_rows']} |", f"| Labeled rows scored | {m['n_labeled']} |"]
    if m["accuracy"] is not None:
        lines.append(f"| Exact-match accuracy | {m['correct']}/{m['n_labeled']} = {_pct(m['accuracy'])} |")
    if m["valid_rate"] is not None:
        lines.append(f"| Valid JSON after at most one repair | {m['n_valid']}/{m['n_rows']} = {_pct(m['valid_rate'])} |")
        lines.append(f"| Rows that needed the repair retry | {m['n_repaired']} |")
    lines += [
        f"| Input tokens | {m['input_tokens']:,} |",
        f"| Output tokens | {m['output_tokens']:,} |",
        f"| Cost at list price | {_usd(m['cost_total'])} |",
        f"| Cost per case | {_usd(m['cost_per_case'])} |",
        f"| Latency mean / p50 / p95 | {_ms(m['latency_mean_ms'])} / {_ms(m['latency_p50_ms'])} / {_ms(m['latency_p95_ms'])} |",
        "",
        "Accuracy counts a row as wrong if its output was invalid. Cost includes the repair retry.",
        "",
    ]

    lines += ["## Decision mix", "", "| Decision | Count |", "| --- | --- |"]
    for d, n in sorted(m["decision_mix"].items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| {d} | {n} |")
    lines.append("")

    if m["n_labeled"]:
        lines += ["## Per class", "", "| Label | Rows | Correct | Recall | Precision |", "| --- | --- | --- | --- | --- |"]
        for c in m["per_class"]:
            lines.append(
                f"| {c['label']} | {c['support']} | {c['correct']} | {_pct(c['recall'])} | {_pct(c['precision'])} |"
            )
        lines.append("")

        labels = m["labels"]
        lines += [
            "## Confusion matrix",
            "",
            "Rows are the label. Columns are the model decision.",
            "",
            "| label \\ model | " + " | ".join(labels) + " |",
            "| --- |" + " --- |" * len(labels),
        ]
        for a in labels:
            cells = [str(m["confusion"].get(f"{a}|{b}", 0)) for b in labels]
            lines.append(f"| **{a}** | " + " | ".join(cells) + " |")
        lines.append("")

        if m["mismatches"]:
            lines += ["## Mismatches", "", "| Dispute | Label | Model | Clause | Reason |", "| --- | --- | --- | --- | --- |"]
            for r in m["mismatches"]:
                lines.append(
                    f"| {r.get('dispute_id', '')} | {r['label']} | {predicted(r)} | "
                    f"{_cell(r.get('policy_clause', ''))} | {_cell(str(r.get('reason', ''))[:100])} |"
                )
            lines.append("")
    else:
        lines += ["No labeled rows, so there is no accuracy to report.", ""]

    lines += [
        "## Notes",
        "",
        "- Labels come from a rule checker (see src/dispute_triage/labels.py). They are only as good as that checker.",
        "- Cost uses the list prices in src/dispute_triage/pricing.py. Check your own bill after a run.",
        "",
    ]
    return "\n".join(lines)
